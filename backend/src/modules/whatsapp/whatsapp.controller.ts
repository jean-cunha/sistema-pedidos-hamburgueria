import { Request, Response } from 'express';
import { env } from '../../config/env';
import {
  isValidSignature,
  storeInboundMessages,
  routeWebhookChanges,
  extractMessageTimestamp,
  extractTextContent,
  resumeConversation as resumeConversationService,
  getInboxConversations,
  getConversationMessages,
  markConversationRead,
  sendPanelMessage,
  WindowClosedError,
} from './whatsapp.service';
import { handleMessageEcho } from './humanTakeover';
import { processDueTurns } from './turnQueue';
import * as embeddedSignupService from './embeddedSignup.service';
import {
  connectWhatsappSchema,
  inboxQuerySchema,
  threadQuerySchema,
  panelReplySchema,
} from './whatsapp.schema';
import { prisma } from '../../config/prisma';
import { createLog } from '../../utils/logger';
import { getIO } from '../../socket/socket';

export const verify = (req: Request, res: Response) => {
  const mode = req.query['hub.mode'];
  const token = req.query['hub.verify_token'];
  const challenge = req.query['hub.challenge'];

  // Sem token configurado, nada a comparar -- nunca deixa passar (um
  // `undefined === undefined` acidental validaria qualquer requisição).
  if (!env.META_VERIFY_TOKEN) {
    console.error('[WHATSAPP_CONFIG_MISSING] META_VERIFY_TOKEN não configurado -- verificação recusada.');
    res.sendStatus(403);
    return;
  }
  if (mode === 'subscribe' && token === env.META_VERIFY_TOKEN) {
    res.status(200).send(challenge);
    return;
  }
  res.sendStatus(403);
};

export const receive = async (req: Request, res: Response) => {
  const signature = req.headers['x-hub-signature-256'] as string | undefined;

  if (!req.rawBody || !isValidSignature(req.rawBody, signature)) {
    res.sendStatus(401);
    return;
  }

  // O 200 diz ao Meta "pode esquecer esta mensagem", então só sai depois que
  // ela está no banco e na fila. Se a gravação falhar, o 500 faz o Meta
  // entregar de novo. Responder ao cliente é trabalho da fila (turnQueue.ts).
  let novas: Awaited<ReturnType<typeof storeInboundMessages>>;
  try {
    // Fase 15.1 -- um percurso só do payload, decidindo por change.field.
    const { messages, echoes } = await routeWebhookChanges(req.body);
    console.log('[WHATSAPP_WEBHOOK_RECEIVED]', { messages: messages.length, echoes: echoes.length });

    // Fase 15.4 -- eco de mensagem que o humano mandou pelo app WhatsApp
    // Business (Coexistence): pausa o bot antes de a fila andar.
    for (const echo of echoes) {
      await handleMessageEcho(echo);
    }
    novas = await storeInboundMessages(messages);
  } catch (err) {
    console.error('Erro ao gravar webhook do WhatsApp:', err);
    res.sendStatus(500);
    return;
  }
  res.sendStatus(200);

  // Fase 17.3 -- a thread aberta no painel recebe a mensagem em tempo real,
  // sempre depois da escrita. Só no /staff: é conteúdo de conversa de cliente.
  for (const { message, conversationId } of novas) {
    getIO().of('/staff').emit('whatsapp:message_received', {
      conversationId,
      phone: message.from,
      content: extractTextContent(message),
      createdAt: extractMessageTimestamp(message),
    });
  }
  void processDueTurns();
};

// ---------------------------------------------------------------------------
// FASE 17 -- CAIXA DE ENTRADA
// Estas rotas são AUTENTICADAS apesar do prefixo /webhook/ -- o prefixo é
// histórico (a Fase 13 montou o módulo inteiro sob ele). Mesma observação já
// feita na rota /connect.
// ---------------------------------------------------------------------------

export const listConversations = async (req: Request, res: Response, next: (err: unknown) => void) => {
  try {
    const { limit, cursor, view } = inboxQuerySchema.parse(req.query);
    res.json(await getInboxConversations({ limit, cursor, view }));
  } catch (err) {
    next(err);
  }
};

export const listMessages = async (req: Request, res: Response, next: (err: unknown) => void) => {
  try {
    const { limit, before } = threadQuerySchema.parse(req.query);
    res.json(await getConversationMessages(Number(req.params.id), { limit, before }));
  } catch (err) {
    next(err);
  }
};

export const replyToConversation = async (req: Request, res: Response, next: (err: unknown) => void) => {
  try {
    const { text } = panelReplySchema.parse(req.body);
    const saved = await sendPanelMessage(Number(req.params.id), text, req.user!);
    res.status(201).json(saved);
  } catch (err) {
    // Janela de 24h fechada é 409 com mensagem explícita, não 500 genérico:
    // é a diferença entre a equipe entender o que houve e achar que o sistema
    // quebrou.
    if (err instanceof WindowClosedError) {
      res.status(err.status).json({ error: err.message, windowExpiresAt: err.windowExpiresAt });
      return;
    }
    next(err);
  }
};

export const markRead = async (req: Request, res: Response, next: (err: unknown) => void) => {
  try {
    res.json(await markConversationRead(Number(req.params.id)));
  } catch (err) {
    next(err);
  }
};

export const resumeConversation = async (req: Request, res: Response, next: (err: unknown) => void) => {
  try {
    const id = Number(req.params.id);
    const conversation = await resumeConversationService(id);
    await createLog(prisma, {
      userId: req.user?.userId,
      username: req.user?.username ?? 'desconhecido',
      action: 'WHATSAPP_BOT_RESUMED',
      details: { conversationId: id, phone: conversation.phone },
    });
    res.json(conversation);
  } catch (err) {
    next(err);
  }
};

// FASE 15.3 -- ver nota de "não testado ao vivo" em embeddedSignup.service.ts.
export const connectBusinessAccount = async (req: Request, res: Response, next: (err: unknown) => void) => {
  try {
    // Zod como em todo input deste projeto (<modulo>.schema.ts + .parse no
    // controller): ZodError já vira 400 no errorHandler.
    const input = connectWhatsappSchema.parse(req.body);
    const account = await embeddedSignupService.connectBusinessAccount(input, req.user!);
    res.status(201).json(account);
  } catch (err) {
    next(err);
  }
};

export const getBusinessAccount = async (req: Request, res: Response, next: (err: unknown) => void) => {
  try {
    const account = await embeddedSignupService.getActiveBusinessAccount();
    res.json(account);
  } catch (err) {
    next(err);
  }
};

export const disconnectBusinessAccount = async (req: Request, res: Response, next: (err: unknown) => void) => {
  try {
    const id = Number(req.params.id);
    const account = await embeddedSignupService.disconnectBusinessAccount(id, req.user!);
    res.json(account);
  } catch (err) {
    next(err);
  }
};
