import type { Prisma, WhatsappTurn } from '@prisma/client';
import { prisma } from '../../config/prisma';
import { createLog } from '../../utils/logger';
import { getRecentHistory, toChatFormat } from './conversationHistory';
import { HUMAN_TAKEOVER_UNPAUSE_MINUTES, pauseForHumanReview, shouldAutoUnpause } from './humanTakeover';
import { callOpenAI } from './openaiClient';
import { buildSystemPrompt } from './promptBuilder';
import { looksLikeJsonPayload, runToolLoop } from './toolLoop';
import {
  dispatchToolCall,
  extractMessageTimestamp,
  NON_TEXT_REPLIES,
  NON_TEXT_REPLY_DEFAULT,
  resumeConversation,
} from './whatsapp.service';
import { isRateLimited } from './whatsappRateLimit';

// Acima disso a mensagem não é mais uma ordem. Um "pode fechar" que ficou preso
// numa queda longa viraria um lanche pronto para quem já jantou.
const STALE_AFTER_MINUTES = 15;

const HANDOFF_REPLY = 'Já chamei um atendente pra te ajudar, só um instante 👍';
const REVIEW_REPLY = 'Só um instante, vou confirmar isso com a nossa equipe.';
const STALE_REPLY =
  'Desculpa a demora! Tivemos um problema técnico e só vi sua mensagem agora. Ainda posso te ajudar com o pedido?';

const money = (value: Prisma.Decimal | number) => `R$ ${Number(value).toFixed(2).replace('.', ',')}`;
const orderConfirmation = (order: { id: number; total: Prisma.Decimal | number }) =>
  `Pedido nº *${order.id}* confirmado! Total: *${money(order.total)}*.`;

// O que a função acabou de FAZER, em texto que não depende do modelo. É o que o
// cliente recebe se a OpenAI falhar ou o servidor cair antes da resposta final.
function describeEffect(name: string, rawResult: string): string | null {
  let result: { sucesso?: boolean; numero_pedido?: number; total?: number };
  try {
    result = JSON.parse(rawResult);
  } catch {
    return null;
  }
  if (!result.sucesso) return null;
  if (name === 'criar_pedido') return orderConfirmation({ id: result.numero_pedido!, total: result.total! });
  if (name === 'cancelar_pedido_ativo') return `Pedido nº *${result.numero_pedido}* cancelado.`;
  if (name === 'transferir_para_humano') return HANDOFF_REPLY;
  return null;
}

const mentionsOrder = (text: string, orderId: number) => new RegExp(`(^|\\D)${orderId}(\\D|$)`).test(text);

export interface TurnReply {
  text: string;
  source?: unknown;
}

// Decide o que responder às mensagens pendentes da conversa. null = não
// responder (conversa com um humano). Pode rodar mais de uma vez para o mesmo
// atendimento, então tudo que já aconteceu é conferido antes de agir.
export async function decideReply(
  turn: WhatsappTurn,
  phone: string,
  saveReply: (text: string) => Promise<void>
): Promise<TurnReply | null> {
  const { conversationId } = turn;

  // Tentativa anterior já agiu: só falta avisar o cliente.
  const existingOrder = await prisma.order.findFirst({
    where: {
      whatsappMessage: { conversationId, id: { gte: turn.firstMessageId, lte: turn.lastMessageId } },
      status: { not: 'CANCELADO' },
    },
    orderBy: { id: 'desc' },
    select: { id: true, total: true, whatsappMessageId: true },
  });
  if (turn.replyText || existingOrder) {
    // Este aviso só cobre o que o cliente escreveu até ali; finishTurn abre
    // outro atendimento para o que veio depois.
    turn.lastMessageId = turn.replyUpToId ?? existingOrder!.whatsappMessageId!;
    const parts = [turn.replyText];
    if (existingOrder && !mentionsOrder(turn.replyText ?? '', existingOrder.id)) parts.push(orderConfirmation(existingOrder));
    return { text: parts.filter(Boolean).join('\n') };
  }

  let conversation = await prisma.whatsappConversation.findUniqueOrThrow({ where: { id: conversationId } });
  if (conversation.botPaused) {
    if (!shouldAutoUnpause(conversation, turn.previousMessageAt)) {
      console.log('[WHATSAPP_BOT_PAUSED_SKIP]', { phone, conversationId });
      return null; // silenciado de verdade -- nem chama a OpenAI
    }
    // Despausa preguiçosa, sem cron. Não vale para a pausa de segurança do
    // próprio bot (o guard está em shouldAutoUnpause).
    conversation = await resumeConversation(conversationId);
    await createLog(prisma, {
      username: 'Bot WhatsApp',
      action: 'WHATSAPP_BOT_AUTO_RESUMED',
      details: { conversationId, phone, afterMinutes: HUMAN_TAKEOVER_UNPAUSE_MINUTES },
    });
    console.log('[WHATSAPP_BOT_AUTO_RESUME]', { conversationId, afterMinutes: HUMAN_TAKEOVER_UNPAUSE_MINUTES });
  }

  if (await isRateLimited(phone)) {
    console.log('[WHATSAPP_RATE_LIMITED]', { phone, conversationId });
    return { text: 'Recebi muitas mensagens suas em pouco tempo, aguarda um instante e tenta de novo.' };
  }

  const pending = await prisma.whatsappMessage.findMany({
    where: { conversationId, direction: 'IN', id: { gte: turn.firstMessageId, lte: turn.lastMessageId } },
    orderBy: { id: 'asc' },
  });
  if (pending.length === 0) return null;
  const payloads = pending.map((m) => m.rawPayload as Record<string, unknown>);

  // Sem transcrição/visão, não tem o que mandar pro modelo -- resposta fixa por
  // tipo, sem gastar chamada de OpenAI (ver NON_TEXT_REPLIES).
  const nonText = payloads.filter((p) => p.type !== 'text').at(-1);
  const nonTextReply = nonText
    ? (typeof nonText.type === 'string' && NON_TEXT_REPLIES[nonText.type]) || NON_TEXT_REPLY_DEFAULT
    : null;
  if (nonText) console.log('[WHATSAPP_NON_TEXT_MESSAGE]', { phone, conversationId, type: nonText.type });
  if (nonTextReply && payloads.every((p) => p.type !== 'text')) return { text: nonTextReply };

  const newestAt = extractMessageTimestamp(payloads[payloads.length - 1], pending[pending.length - 1].createdAt);
  if (Date.now() - newestAt.getTime() > STALE_AFTER_MINUTES * 60_000) {
    console.warn('[WHATSAPP_STALE_MESSAGE]', { phone, conversationId, newestAt });
    return { text: STALE_REPLY };
  }

  const effects: string[] = [];
  try {
    const systemPrompt = await buildSystemPrompt(new Date(), conversation.deliveryGraceUntil);
    const history = toChatFormat(await getRecentHistory(conversationId, turn));
    const { replyText, calledTools, lastCompletion, exhausted } = await runToolLoop({
      systemPrompt,
      history,
      callModel: callOpenAI,
      dispatch: async (name, args) => {
        const result = await dispatchToolCall(name, args, conversationId, phone, turn.lastMessageId);
        const effect = describeEffect(name, result);
        if (effect) {
          effects.push(effect);
          await saveReply(effects.join('\n'));
        }
        return result;
      },
    });
    let text = replyText;

    // calledTools cobre TODAS as rodadas: a transferência pode ter sido
    // decidida na segunda. Resposta fixa, não o que o modelo escrever depois.
    if (calledTools.includes('transferir_para_humano')) {
      text = effects.join('\n') || HANDOFF_REPLY;
    } else if (exhausted) {
      // Estourou o teto de rodadas e o modelo ainda queria chamar função.
      // Insistir é queimar chamada de API; vai pra fila humana.
      console.error('[WHATSAPP_BOT_TOOL_LOOP_EXHAUSTED]', { conversationId, calledTools });
      text = [...effects, REVIEW_REPLY].join('\n');
      await saveReply(text);
      await pauseForHumanReview(conversationId, 'TOOL_LOOP_EXHAUSTED', phone, { calledTools });
    } else if (looksLikeJsonPayload(text)) {
      // O modelo escreveu os argumentos da função no texto em vez de chamá-la.
      // O cliente NUNCA pode ver isso, e a ação que ele tentou não aconteceu.
      console.error('[WHATSAPP_BOT_JSON_LEAK]', { conversationId, raw: text });
      const raw = text;
      text = [...effects, REVIEW_REPLY].join('\n');
      await saveReply(text);
      await pauseForHumanReview(conversationId, 'JSON_LEAK', phone, { raw });
    } else if (!text.trim()) {
      // Texto vazio derruba o envio no Meta ("text.body is required").
      console.error('[WHATSAPP_BOT_EMPTY_REPLY]', { conversationId, calledTools });
      text = effects.join('\n') || 'Não consegui te responder agora. Pode me mandar de novo, por favor?';
    }

    console.log('[WHATSAPP_BOT_REPLY]', { conversationId, replyText: text });
    return { text: nonTextReply ? `${text}\n\n${nonTextReply}` : text, source: lastCompletion };
  } catch (err) {
    // A ação já aconteceu; repetir o atendimento só arriscaria repeti-la.
    if (effects.length === 0) throw err;
    console.error('[WHATSAPP_BOT_FAILURE_AFTER_EFFECT]', { conversationId, error: err });
    return { text: effects.join('\n') };
  }
}
