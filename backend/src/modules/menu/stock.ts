import { Prisma } from '@prisma/client';
import { prisma } from '../../config/prisma';
import { getIO } from '../../socket/socket';

// Estoque é OPCIONAL por item. stock null = item não contado (lanche feito na
// hora), vale só a chave manual `available`. stock número = unidades que ainda
// podem ser vendidas. As duas coisas são independentes de propósito: a equipe
// pode tirar do ar um item que ainda tem unidade.
export function isSellable(item: { available: boolean; stock: number | null }): boolean {
  return item.available && (item.stock === null || item.stock > 0);
}

type StockLine = { menuItemId: number; quantity: number; extras: Array<{ menuItemId: number; quantity: number }> };

// Soma por item do cardápio: o mesmo refrigerante pode vir em duas linhas do
// pedido, e acréscimo é multiplicado pela quantidade do lanche. Ordenado por ID
// para que dois pedidos com os mesmos itens travem as linhas sempre na mesma
// ordem -- em ordens diferentes, um esperaria pelo outro (deadlock).
export function sumByMenuItem(lines: StockLine[]): Array<{ menuItemId: number; quantity: number }> {
  const totals = new Map<number, number>();
  const add = (id: number, quantity: number) => totals.set(id, (totals.get(id) ?? 0) + quantity);
  for (const line of lines) {
    add(line.menuItemId, line.quantity);
    for (const extra of line.extras) add(extra.menuItemId, extra.quantity * line.quantity);
  }
  return [...totals]
    .map(([menuItemId, quantity]) => ({ menuItemId, quantity }))
    .sort((a, b) => a.menuItemId - b.menuItemId);
}

export function assertEnoughStock(item: { name: string; stock: number | null }, quantity: number): void {
  if (item.stock === null || item.stock >= quantity) return;
  throw {
    status: 409,
    message: item.stock === 0
      ? `O item '${item.name}' acabou de esgotar.`
      : `Só ${item.stock === 1 ? 'resta 1 unidade' : `restam ${item.stock} unidades`} de '${item.name}'.`,
  };
}

// Baixa o estoque DENTRO da transação do pedido e devolve o que saiu. Quem
// decide a disputa é o banco: conferir e descontar são um UPDATE só, com a
// condição no WHERE. Dois clientes na última unidade: o segundo espera o
// primeiro terminar, a condição é reavaliada e não casa mais. Ler o estoque e
// descontar em dois passos venderia a mesma unidade para os dois.
export async function takeStock(tx: Prisma.TransactionClient, lines: StockLine[]) {
  const wanted = sumByMenuItem(lines);
  const counted = await tx.menuItem.findMany({
    where: { id: { in: wanted.map((w) => w.menuItemId) }, stock: { not: null } },
    select: { id: true },
  });
  const countedIds = new Set(counted.map((c) => c.id));

  const taken: Array<{ menuItemId: number; quantity: number }> = [];
  const soldOutIds: number[] = [];
  for (const { menuItemId, quantity } of wanted) {
    if (!countedIds.has(menuItemId)) continue;
    const [updated] = await tx.menuItem.updateManyAndReturn({
      where: { id: menuItemId, stock: { gte: quantity } },
      data: { stock: { decrement: quantity } },
      select: { stock: true },
    });
    if (!updated) {
      const current = await tx.menuItem.findUniqueOrThrow({ where: { id: menuItemId }, select: { name: true, stock: true } });
      assertEnoughStock(current, quantity);
      continue; // deixou de ser contado neste instante
    }
    taken.push({ menuItemId, quantity });
    if (updated.stock === 0) soldOutIds.push(menuItemId);
  }
  return { taken, soldOutIds };
}

// Devolve exatamente o que o pedido tirou, e apaga o registro: sem registro
// não há segunda devolução. Pedido antigo ou de item não contado não tem
// registro e não devolve nada.
export async function releaseStock(tx: Prisma.TransactionClient, orderId: number): Promise<number[]> {
  const reservations = await tx.stockReservation.findMany({ where: { orderId }, orderBy: { menuItemId: 'asc' } });
  for (const { menuItemId, quantity } of reservations) {
    await tx.menuItem.updateMany({
      where: { id: menuItemId, stock: { not: null } },
      data: { stock: { increment: quantity } },
    });
  }
  await tx.stockReservation.deleteMany({ where: { orderId } });
  return reservations.map((r) => r.menuItemId);
}

// Chamar DEPOIS do commit. Lê o estado atual em vez de confiar no que a
// transação viu, porque outro pedido pode ter mudado o estoque nesse meio
// tempo. Nunca lança: o pedido já foi gravado, e falhar aqui faria o cliente
// receber erro e pedir de novo.
export async function broadcastAvailability(menuItemIds: number[]): Promise<void> {
  if (menuItemIds.length === 0) return;
  try {
    const items = await prisma.menuItem.findMany({
      where: { id: { in: menuItemIds } },
      select: { id: true, available: true, stock: true },
    });
    for (const item of items) {
      const event = { menuItemId: item.id, available: isSellable(item) };
      getIO().of('/staff').emit('menu:availability_changed', event);
      getIO().of('/public').emit('menu:availability_changed', event);
    }
  } catch (error) {
    console.error('[MENU_AVAILABILITY_BROADCAST_FAILED]', { menuItemIds, error });
  }
}
