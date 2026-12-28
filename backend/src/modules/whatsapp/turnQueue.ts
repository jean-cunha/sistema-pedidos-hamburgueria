import crypto from 'node:crypto';
import { Prisma, type WhatsappTurn } from '@prisma/client';
import { env } from '../../config/env';
import { prisma } from '../../config/prisma';
import { pauseForHumanReview } from './humanTakeover';
import { sendWhatsappText } from './sendMessage';
import { decideReply } from './turnReply';

// Fila de atendimento do bot, no próprio Postgres. Uma linha por CONVERSA que
// está devendo resposta; tabela vazia = ninguém esperando.
//
// A linha nasce na mesma transação que grava a mensagem do cliente e só some
// quando a resposta saiu. Se o processo morrer no meio, a reserva (lease)
// vence e outro ciclo continua de onde parou.
const TICK_MS = 1000;
const MAX_PARALLEL = 5;
export const MAX_ATTEMPTS = 6;

// Outro processo assumiu a conversa enquanto este estava parado. Quem perdeu a
// reserva não pode mais responder.
class LeaseLostError extends Error {}

const leaseEnd = () => new Date(Date.now() + env.WHATSAPP_LEASE_MS);

// Roda dentro da transação que grava a mensagem (ver storeInboundMessages).
// Mensagem que chega com a conversa já na fila só estica a linha: "sim" e "pode
// fechar" em seguida são UM atendimento, não dois.
export async function enqueueTurn(
  tx: Prisma.TransactionClient,
  params: { conversationId: number; messageId: number; phoneNumberId?: string; previousMessageAt: Date | null }
): Promise<void> {
  const { conversationId, messageId, previousMessageAt } = params;
  const phoneNumberId = params.phoneNumberId ?? null;
  const runAt = new Date();
  await tx.whatsappTurn.upsert({
    where: { conversationId },
    create: { conversationId, firstMessageId: messageId, lastMessageId: messageId, phoneNumberId, previousMessageAt, runAt },
    update: { lastMessageId: messageId, phoneNumberId, runAt },
  });
}

async function claimTurn(): Promise<WhatsappTurn | null> {
  const now = new Date();
  const due = { runAt: { lte: now }, OR: [{ leaseUntil: null }, { leaseUntil: { lt: now } }] };
  const candidates = await prisma.whatsappTurn.findMany({
    where: due,
    orderBy: { runAt: 'asc' },
    take: MAX_PARALLEL * 2,
    select: { conversationId: true },
  });
  for (const { conversationId } of candidates) {
    // Compare-and-set: se outro ciclo pegou primeiro, o where não casa.
    const [turn] = await prisma.whatsappTurn.updateManyAndReturn({
      where: { conversationId, ...due },
      data: { leaseToken: crypto.randomUUID(), leaseUntil: leaseEnd(), attempts: { increment: 1 } },
    });
    if (turn) return turn;
  }
  return null;
}

// Renova a reserva e grava o progresso. Falha se a reserva não é mais nossa.
async function hold(turn: WhatsappTurn, data: { replyText?: string; replyUpToId?: number } = {}): Promise<void> {
  const { count } = await prisma.whatsappTurn.updateMany({
    where: { conversationId: turn.conversationId, leaseToken: turn.leaseToken },
    data: { ...data, leaseUntil: leaseEnd() },
  });
  if (count === 0) throw new LeaseLostError();
  Object.assign(turn, data);
}

async function finishTurn(turn: WhatsappTurn): Promise<void> {
  const mine = { conversationId: turn.conversationId, leaseToken: turn.leaseToken };
  const { count } = await prisma.whatsappTurn.deleteMany({ where: { ...mine, lastMessageId: turn.lastMessageId } });
  if (count > 0) return;
  // Chegou mensagem que esta resposta não cobre: começa outro atendimento, só
  // com o que falta.
  await prisma.whatsappTurn.updateMany({
    where: mine,
    data: {
      firstMessageId: turn.lastMessageId + 1,
      previousMessageAt: new Date(),
      replyText: null,
      replyUpToId: null,
      attempts: 0,
      runAt: new Date(),
      leaseToken: null,
      leaseUntil: null,
    },
  });
}

// Desistir nunca é silêncio: a conversa vai para a fila de atendimento humano.
async function giveUp(turn: WhatsappTurn, phone: string, error: unknown): Promise<void> {
  await pauseForHumanReview(turn.conversationId, 'BOT_FAILURE', phone, {
    attempts: turn.attempts,
    error: String(error),
    ...(turn.replyText ? { respostaNaoEntregue: turn.replyText } : {}),
  });
  if (!turn.replyText) {
    await sendWhatsappText(
      phone,
      turn.conversationId,
      'Só um instante, vou confirmar isso com a nossa equipe.',
      undefined,
      turn.phoneNumberId ?? undefined
    ).catch((err) => console.error('[WHATSAPP_BOT_FAILURE_DOUBLE]', { conversationId: turn.conversationId, err }));
  }
  await finishTurn(turn);
}

async function runTurn(turn: WhatsappTurn): Promise<void> {
  const { conversationId } = turn;
  const heartbeat = setInterval(() => {
    hold(turn).catch((err) => console.error('[WHATSAPP_TURN_HEARTBEAT_FAILED]', { conversationId, err }));
  }, env.WHATSAPP_LEASE_MS / 3);

  const saveReply = (replyText: string) => hold(turn, { replyText, replyUpToId: turn.lastMessageId });

  try {
    const { phone } = await prisma.whatsappConversation.findUniqueOrThrow({ where: { id: conversationId } });
    if (turn.attempts > MAX_ATTEMPTS) {
      // Só chega aqui quem derrubou o processo em todas as tentativas.
      await giveUp(turn, phone, 'o processo caiu em todas as tentativas');
      return;
    }

    try {
      const reply = await decideReply(turn, phone, saveReply);
      if (reply) {
        // Gravada ANTES do envio: a próxima tentativa reenvia este texto, não
        // pergunta de novo ao modelo.
        await saveReply(reply.text);
        if (turn.attempts > 1) {
          await prisma.whatsappMessage.updateMany({
            where: { conversationId, direction: 'OUT', deliveryStatus: 'PENDENTE', sentByName: null },
            data: { deliveryStatus: 'FALHOU', failureReason: 'O servidor reiniciou durante o envio; a resposta foi reenviada.' },
          });
        }
        await sendWhatsappText(phone, conversationId, reply.text, reply.source, turn.phoneNumberId ?? undefined);
      }
      await finishTurn(turn);
    } catch (err) {
      if (err instanceof LeaseLostError) throw err;
      console.error('[WHATSAPP_BOT_FAILURE]', { conversationId, attempt: turn.attempts, error: err });
      if (turn.attempts >= MAX_ATTEMPTS) {
        await giveUp(turn, phone, err);
        return;
      }
      await prisma.whatsappTurn.updateMany({
        where: { conversationId, leaseToken: turn.leaseToken },
        data: {
          runAt: new Date(Date.now() + env.WHATSAPP_RETRY_BASE_MS * 2 ** (turn.attempts - 1)),
          leaseToken: null,
          leaseUntil: null,
        },
      });
    }
  } catch (err) {
    // Banco fora ou reserva perdida: não há o que gravar. A linha continua lá,
    // e a reserva vencida devolve a conversa para a fila.
    console.error('[WHATSAPP_TURN_ABANDONED]', { conversationId, error: err });
  } finally {
    clearInterval(heartbeat);
  }
}

let running = 0;

// Atende o que estiver vencido, até MAX_PARALLEL conversas por vez. Nunca lança.
export async function processDueTurns(): Promise<void> {
  while (running < MAX_PARALLEL) {
    running += 1;
    let turn: WhatsappTurn | null = null;
    try {
      turn = await claimTurn();
    } catch (err) {
      console.error('[WHATSAPP_TURN_CLAIM_FAILED]', err);
    }
    if (!turn) {
      running -= 1;
      return;
    }
    void runTurn(turn).finally(() => {
      running -= 1;
      void processDueTurns();
    });
  }
}

export function startTurnWorker(): NodeJS.Timeout {
  void processDueTurns(); // o que ficou pendente da última execução
  const timer = setInterval(() => void processDueTurns(), TICK_MS);
  timer.unref();
  return timer;
}
