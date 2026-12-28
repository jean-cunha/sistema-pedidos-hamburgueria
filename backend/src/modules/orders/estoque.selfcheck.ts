// Self-check de INTEGRAÇÃO e carga do estoque: precisa de um Postgres de TESTE
// com migrations e seed aplicados. Dentro de backend/:
//
//   DATABASE_URL="postgresql://.../pedidos_teste" \
//     npx tsx src/modules/orders/estoque.selfcheck.ts
//
// Sobe o servidor de verdade e dispara os pedidos por HTTP, todos ao mesmo
// tempo, na mesma rota que o site usa. O X-Forwarded-For diferente por cliente
// existe porque a rota limita pedidos por IP.
import assert from 'node:assert';
import { assertTestDatabase } from '../../utils/selfcheckDb';

assertTestDatabase();

const PORT = process.env.SELFCHECK_PORT ?? '3999';
Object.assign(process.env, { NODE_ENV: 'test', JWT_SECRET: 'segredo-de-teste-jwt', PORT });
const BASE = `http://127.0.0.1:${PORT}`;
const ADM = { role: 'ADM', userId: 1, username: 'selfcheck' };

type Linha = { menuItemId: number; quantity: number; extras?: Array<{ menuItemId: number; quantity: number }> };

let proximoIp = 0;
function novoIp(): string {
  proximoIp += 1;
  return `10.${(proximoIp >> 16) & 255}.${(proximoIp >> 8) & 255}.${proximoIp & 255}`;
}

async function comprar(items: Linha[]) {
  const inicio = performance.now();
  const res = await fetch(`${BASE}/api/public/orders`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Forwarded-For': novoIp() },
    body: JSON.stringify({ type: 'RETIRADA', paymentMethod: 'PIX', customerName: 'Selfcheck', customerPhone: '31900000000', items }),
  });
  const body = (await res.json()) as { id?: number; error?: string };
  return { status: res.status, body, ms: performance.now() - inicio };
}
type Compra = Awaited<ReturnType<typeof comprar>>;

function contar(compras: Compra[]) {
  const vendidos = compras.filter((c) => c.status === 201).length;
  const recusados = compras.filter((c) => c.status === 409).length;
  const outros = compras.filter((c) => c.status !== 201 && c.status !== 409);
  assert.strictEqual(outros.length, 0, `${outros.length} erros inesperados, ex.: ${outros[0]?.status} ${outros[0]?.body.error}`);
  return { vendidos, recusados };
}
function p95(compras: Compra[]): number {
  const tempos = compras.map((c) => c.ms).sort((a, b) => a - b);
  return Math.round(tempos[Math.ceil(tempos.length * 0.95) - 1]);
}
const vezes = <T>(n: number, fn: (i: number) => Promise<T>) => Promise.all(Array.from({ length: n }, (_, i) => fn(i)));

async function main() {
  const { prisma } = await import('../../config/prisma');
  const { Prisma } = await import('@prisma/client');
  const { ordersService } = await import('./orders.service');
  const { updateStock } = await import('../menu/menu.service');
  await import('../../server');
  for (let i = 0; ; i += 1) {
    try { await fetch(`${BASE}/api/public/config`); break; } catch (err) { if (i > 50) throw err; await new Promise((r) => setTimeout(r, 100)); }
  }

  await prisma.systemConfig.update({
    where: { id: 1 },
    data: { trailerOpen: true, scheduledCloseAt: new Date(Date.now() + 60 * 60_000) },
  });
  const [a, b] = await prisma.menuItem.findMany({ where: { category: 'BEBIDAS', archived: false }, orderBy: { id: 'asc' }, take: 2 });
  const lanche = await prisma.menuItem.findFirstOrThrow({ where: { category: 'HOT_DOGS', archived: false, requiredChoice: { equals: Prisma.AnyNull } } });
  const acrescimo = await prisma.menuItem.findFirstOrThrow({ where: { category: 'ACRESCIMOS', archived: false } });
  const contados = [a, b, acrescimo];

  const definir = (id: number, stock: number | null) => prisma.menuItem.update({ where: { id }, data: { stock, available: true } });
  const estoque = async (id: number) => (await prisma.menuItem.findUniqueOrThrow({ where: { id } })).stock;
  const unidadesVendidas = async (id: number, desde: number) =>
    (await prisma.orderItem.aggregate({ _sum: { quantity: true }, where: { menuItemId: id, orderId: { gt: desde } } }))._sum.quantity ?? 0;
  const ultimoPedido = async () => (await prisma.order.aggregate({ _max: { id: true } }))._max.id ?? 0;
  const mudar = (id: number, status: string) => ordersService.updateOrderStatus(id, status as never, 'selfcheck', ADM);
  async function comprarUm(items: Linha[]): Promise<number> {
    const c = await comprar(items);
    assert.strictEqual(c.status, 201, c.body.error);
    return c.body.id!;
  }
  const recusa = (p: Promise<unknown>, mensagem: RegExp) =>
    assert.rejects(p, (e: { status?: number; message?: string }) => e.status === 409 && mensagem.test(e.message ?? ''));

  const falhas: string[] = [];
  async function caso(nome: string, fn: () => Promise<string | void>) {
    try {
      const detalhe = await fn();
      console.log(`ok     ${nome}${detalhe ? ` (${detalhe})` : ''}`);
    } catch (err) {
      falhas.push(nome);
      console.log(`FALHOU ${nome}: ${(err as Error).message.split('\n')[0]}`);
    }
  }

  await caso('500 clientes na última unidade: 1 venda, estoque 0', async () => {
    await definir(a.id, 1);
    const antes = await ultimoPedido();
    const compras = await vezes(500, () => comprar([{ menuItemId: a.id, quantity: 1 }]));
    const { vendidos, recusados } = contar(compras);
    assert.deepStrictEqual([vendidos, recusados], [1, 499], `${vendidos} vendas da mesma unidade`);
    assert.strictEqual(await unidadesVendidas(a.id, antes), 1);
    assert.strictEqual(await estoque(a.id), 0);
    return `p95 ${p95(compras)} ms`;
  });

  await caso('500 clientes em 50 unidades: 50 vendas, estoque 0', async () => {
    await definir(a.id, 50);
    const antes = await ultimoPedido();
    const compras = await vezes(500, () => comprar([{ menuItemId: a.id, quantity: 1 }]));
    const { vendidos, recusados } = contar(compras);
    assert.deepStrictEqual([vendidos, recusados], [50, 450], `${vendidos} vendas de 50 unidades`);
    assert.strictEqual(await unidadesVendidas(a.id, antes), 50);
    assert.strictEqual(await estoque(a.id), 0);
    return `p95 ${p95(compras)} ms`;
  });

  await caso('500 clientes em item não contado: 500 vendas', async () => {
    await definir(a.id, null);
    const compras = await vezes(500, () => comprar([{ menuItemId: a.id, quantity: 1 }]));
    const { vendidos } = contar(compras);
    assert.strictEqual(vendidos, 500);
    return `p95 ${p95(compras)} ms`;
  });

  await caso('200 pedidos com os mesmos itens em ordem trocada não travam', async () => {
    await definir(a.id, 60);
    await definir(b.id, 60);
    const linhas = [{ menuItemId: a.id, quantity: 1 }, { menuItemId: b.id, quantity: 1 }];
    const { vendidos } = contar(await vezes(200, (i) => comprar(i % 2 ? linhas : [...linhas].reverse())));
    assert.strictEqual(vendidos, 60);
    assert.deepStrictEqual([await estoque(a.id), await estoque(b.id)], [0, 0]);
  });

  await caso('um item esgotado recusa o pedido inteiro, sem baixar o outro', async () => {
    await definir(a.id, 5);
    await definir(b.id, 0);
    const c = await comprar([{ menuItemId: a.id, quantity: 1 }, { menuItemId: b.id, quantity: 1 }]);
    assert.strictEqual(c.status, 409);
    assert.match(c.body.error ?? '', /acabou de esgotar/);
    assert.strictEqual(await estoque(a.id), 5);
  });

  await caso('mesmo item em duas linhas soma; acréscimo multiplica pelo lanche', async () => {
    await definir(a.id, 3);
    const c = await comprar([{ menuItemId: a.id, quantity: 2 }, { menuItemId: a.id, quantity: 2 }]);
    assert.strictEqual(c.status, 409);
    assert.match(c.body.error ?? '', /restam 3 unidades/);
    await definir(acrescimo.id, 10);
    await comprarUm([{ menuItemId: lanche.id, quantity: 2, extras: [{ menuItemId: acrescimo.id, quantity: 3 }] }]);
    assert.strictEqual(await estoque(acrescimo.id), 4);
    assert.strictEqual(await estoque(lanche.id), null, 'item não contado continua sem número');
  });

  await caso('10 cancelamentos simultâneos devolvem o item uma vez só', async () => {
    await definir(a.id, 5);
    const id = await comprarUm([{ menuItemId: a.id, quantity: 2 }]);
    assert.strictEqual(await estoque(a.id), 3);
    await Promise.allSettled(Array.from({ length: 10 }, () => mudar(id, 'CANCELADO')));
    assert.strictEqual(await estoque(a.id), 5);
  });

  await caso('cancelar pelo WhatsApp também devolve', async () => {
    await definir(a.id, 1);
    const id = await comprarUm([{ menuItemId: a.id, quantity: 1 }]);
    await ordersService.cancelActiveOrderByCustomer(id, '31900000000', 'desisti');
    assert.strictEqual(await estoque(a.id), 1);
  });

  await caso('reabrir um cancelado tira do estoque de novo, ou é recusado', async () => {
    await definir(a.id, 1);
    const id = await comprarUm([{ menuItemId: a.id, quantity: 1 }]);
    await mudar(id, 'CANCELADO');
    await mudar(id, 'AGUARDANDO');
    assert.strictEqual(await estoque(a.id), 0);
    await mudar(id, 'CANCELADO');
    await definir(a.id, 0);
    await recusa(mudar(id, 'AGUARDANDO'), /esgotar/);
    assert.strictEqual((await prisma.order.findUniqueOrThrow({ where: { id } })).status, 'CANCELADO');
  });

  await caso('cancelar depois de entregue não devolve', async () => {
    await definir(a.id, 1);
    const id = await comprarUm([{ menuItemId: a.id, quantity: 1 }]);
    await mudar(id, 'ENTREGUE');
    await mudar(id, 'CANCELADO');
    assert.strictEqual(await estoque(a.id), 0);
    await mudar(id, 'ENTREGUE');
    assert.strictEqual(await estoque(a.id), 0);
  });

  await caso('acerto manual não apaga uma venda feita no meio da edição', async () => {
    await definir(a.id, 10);
    await comprarUm([{ menuItemId: a.id, quantity: 1 }]);
    await recusa(updateStock(a.id, 20, 10, ADM as never), /Agora está em 9/);
    await updateStock(a.id, 20, 9, ADM as never);
    assert.strictEqual(await estoque(a.id), 20);
  });

  await caso('site mostra esgotado quando o estoque zera e volta quando repõe', async () => {
    const noSite = async () => {
      const res = await fetch(`${BASE}/api/public/menu`, { headers: { 'X-Forwarded-For': novoIp() } });
      return ((await res.json()) as Array<{ id: number; available: boolean; stock?: number }>).find((i) => i.id === a.id)!;
    };
    await definir(a.id, 0);
    assert.strictEqual((await noSite()).available, false);
    await definir(a.id, 1);
    assert.strictEqual((await noSite()).available, true);
    assert.ok(!('stock' in (await noSite())), 'a quantidade não é pública');
  });

  await caso('o banco recusa estoque negativo mesmo por fora do código', async () => {
    await assert.rejects(prisma.$executeRaw`UPDATE menu_items SET stock = -1 WHERE id = ${a.id}`, /nao_negativo/);
  });

  for (const item of contados) await definir(item.id, item.stock);
  await prisma.$disconnect();
  if (falhas.length > 0) {
    console.error(`estoque.selfcheck: ${falhas.length} falha(s)`);
    process.exit(1);
  }
  console.log('estoque.selfcheck: OK');
  process.exit(0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
