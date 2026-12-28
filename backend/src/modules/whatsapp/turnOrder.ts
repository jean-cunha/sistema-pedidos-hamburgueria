import { prisma } from '../../config/prisma';

const WINDOW_MINUTES = 60;

// Uma confirmação do cliente vale UM pedido. Devolve o pedido recente da
// conversa enquanto o cliente ainda não escreveu nada DEPOIS de ser avisado
// dele: até lá, "pode fechar" repetido é insistência, não um pedido novo.
export async function findOrderOfTurn(conversationId: number, lastMessageId: number) {
  const order = await prisma.order.findFirst({
    where: {
      whatsappMessage: { conversationId },
      status: { not: 'CANCELADO' },
      createdAt: { gte: new Date(Date.now() - WINDOW_MINUTES * 60_000) },
    },
    orderBy: { id: 'desc' },
    select: { id: true, total: true, createdAt: true },
  });
  if (!order) return null;

  const notice = await prisma.whatsappMessage.findFirst({
    where: { conversationId, direction: 'OUT', deliveryStatus: 'ENVIADA', createdAt: { gte: order.createdAt } },
    orderBy: { id: 'asc' },
    select: { id: true },
  });
  return notice && notice.id < lastMessageId ? null : order;
}
