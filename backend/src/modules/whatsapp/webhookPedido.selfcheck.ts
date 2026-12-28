// Self-check de INTEGRAÇÃO (sem framework de teste no projeto): precisa de um
// Postgres de TESTE com migrations e seed aplicados. Dentro de backend/:
//
//   DATABASE_URL="postgresql://.../pedidos_teste" \
//     npx tsx src/modules/whatsapp/webhookPedido.selfcheck.ts
//
// Chama o receive() de verdade, com assinatura válida e banco de verdade. Só a
// rede é simulada (OpenAI e Graph API), então não gasta token nem manda
// mensagem pra ninguém. Prova três coisas:
//   1. webhook reentregue pelo Meta não faz o bot agir duas vezes;
//   2. quantidade inválida vinda do modelo não vira pedido;
//   3. dois clientes do bot na última unidade: um leva, o outro recebe o motivo.
import assert from 'node:assert';
import crypto from 'node:crypto';
import { createServer } from 'node:http';
import type { Request, Response } from 'express';
import { assertTestDatabase } from '../../utils/selfcheckDb';

assertTestDatabase();

const APP_SECRET = 'segredo-de-teste';
Object.assign(process.env, {
  NODE_ENV: 'test',
  JWT_SECRET: 'segredo-de-teste-jwt',
  META_APP_SECRET: APP_SECRET,
  META_ACCESS_TOKEN: 'token-de-teste',
  META_PHONE_NUMBER_ID: '000000',
  META_GRAPH_BASE_URL: 'http://graph.test',
  OPENAI_API_KEY: 'chave-de-teste',
  OPENAI_MODEL: 'modelo-de-teste',
});

type Item = { nome_item: string; quantidade: number; adicionais?: Array<{ nome_adicional: string; quantidade: number }> };

async function main() {
  // import dinâmico: env.ts lê process.env na carga, então tem que vir depois.
  const { prisma } = await import('../../config/prisma');
  const { initSocket } = await import('../../socket/socket');
  const { receive } = await import('./whatsapp.controller');
  initSocket(createServer());

  await prisma.systemConfig.update({
    where: { id: 1 },
    data: { trailerOpen: true, scheduledCloseAt: new Date(Date.now() + 60 * 60_000) },
  });
  const bebida = await prisma.menuItem.findFirstOrThrow({
    where: { category: 'BEBIDAS', available: true, archived: false },
  });
  const acrescimo = await prisma.menuItem.findFirstOrThrow({
    where: { category: 'ACRESCIMOS', available: true, archived: false },
  });

  // Contagem que tenha sobrado de outro teste recusaria pedidos daqui.
  await prisma.menuItem.updateMany({ where: { id: { in: [bebida.id, acrescimo.id] } }, data: { stock: null } });

  let itensDoModelo: Item[] = [];
  let enviosWhatsapp = 0;
  let resultadosDaTool: Array<{ sucesso?: boolean; erro?: string }> = [];

  globalThis.fetch = (async (input: unknown, init?: { body?: string }) => {
    const url = String(input);
    if (url.startsWith('http://graph.test')) {
      enviosWhatsapp += 1;
      return Response.json({ messages: [{ id: `wamid.out.${crypto.randomUUID()}` }] });
    }
    assert.ok(url.startsWith('https://api.openai.com/'), `rede inesperada no teste: ${url}`);

    const { messages } = JSON.parse(init?.body ?? '{}');
    const ultima = messages[messages.length - 1];
    if (ultima.role === 'tool') {
      resultadosDaTool.push(JSON.parse(ultima.content));
      return Response.json({ choices: [{ message: { role: 'assistant', content: 'Certo!' } }] });
    }
    const args = {
      tipo: 'RETIRADA',
      nome_cliente: 'Cliente Teste',
      bairro: null,
      endereco: null,
      itens: itensDoModelo.map((i) => ({ escolha_obrigatoria: null, adicionais: [], observacoes: null, ...i })),
      forma_pagamento: 'PIX',
      valor_pago_dinheiro: null,
      bairro_confirmado_pelo_cliente: null,
      cliente_confirmou_resumo: true,
    };
    return Response.json({
      choices: [{
        message: {
          role: 'assistant',
          content: null,
          tool_calls: [{ id: 'call_1', type: 'function', function: { name: 'criar_pedido', arguments: JSON.stringify(args) } }],
        },
      }],
    });
  }) as unknown as typeof fetch;

  const novoTelefone = () => `5531${crypto.randomInt(900_000_000, 999_999_999)}`;
  const mensagem = (from: string, id = `wamid.in.${crypto.randomUUID()}`) => ({
    from,
    id,
    type: 'text',
    timestamp: String(Math.floor(Date.now() / 1000)),
    text: { body: 'sim, pode fechar' },
  });

  async function entregar(...messages: Array<ReturnType<typeof mensagem>>) {
    const body = { entry: [{ changes: [{ field: 'messages', value: { messages } }] }] };
    const rawBody = Buffer.from(JSON.stringify(body));
    const assinatura = 'sha256=' + crypto.createHmac('sha256', APP_SECRET).update(rawBody).digest('hex');
    let status = 0;
    await receive(
      { headers: { 'x-hub-signature-256': assinatura }, rawBody, body } as unknown as Request,
      { sendStatus: (s: number) => { status = s; } } as unknown as Response
    );
    assert.strictEqual(status, 200);
    // O 200 sai antes do atendimento: espera a fila responder a todos.
    const phones = messages.map((m) => m.from);
    for (let i = 0; i < 400; i += 1) {
      if ((await prisma.whatsappTurn.count({ where: { conversation: { phone: { in: phones } } } })) === 0) return;
      await new Promise((r) => setTimeout(r, 25));
    }
    assert.fail('a fila não atendeu em 10s');
  }
  const pedidosDe = (phone: string) => prisma.order.findMany({ where: { customerPhone: { endsWith: phone.slice(-8) } } });

  const falhas: string[] = [];
  async function caso(nome: string, fn: () => Promise<void>) {
    enviosWhatsapp = 0;
    resultadosDaTool = [];
    try {
      await fn();
      console.log(`ok     ${nome}`);
    } catch (err) {
      falhas.push(nome);
      console.log(`FALHOU ${nome}: ${(err as Error).message.split('\n')[0]}`);
    }
  }

  const itemValido: Item = { nome_item: bebida.name, quantidade: 2 };

  await caso('reentrega em sequência gera 1 pedido e 1 resposta', async () => {
    itensDoModelo = [itemValido];
    const phone = novoTelefone();
    const msg = mensagem(phone);
    await entregar(msg);
    await entregar(msg);
    const pedidos = await pedidosDe(phone);
    assert.strictEqual(pedidos.length, 1, `${pedidos.length} pedidos criados`);
    assert.strictEqual(enviosWhatsapp, 1, `${enviosWhatsapp} respostas enviadas`);
    assert.strictEqual(Number(pedidos[0].total), Number(bebida.price) * 2);
  });

  await caso('5 entregas simultâneas geram 1 pedido e 1 resposta', async () => {
    itensDoModelo = [itemValido];
    const phone = novoTelefone();
    const msg = mensagem(phone);
    await Promise.all(Array.from({ length: 5 }, () => entregar(msg)));
    const pedidos = await pedidosDe(phone);
    assert.strictEqual(pedidos.length, 1, `${pedidos.length} pedidos criados`);
    assert.strictEqual(enviosWhatsapp, 1, `${enviosWhatsapp} respostas enviadas`);
  });

  await caso('mensagem nova no mesmo POST de uma repetida ainda é atendida', async () => {
    itensDoModelo = [itemValido];
    const repetida = mensagem(novoTelefone());
    const nova = mensagem(novoTelefone());
    await entregar(repetida);
    await entregar(repetida, nova);
    assert.strictEqual((await pedidosDe(repetida.from)).length, 1);
    assert.strictEqual((await pedidosDe(nova.from)).length, 1);
  });

  const invalidos: Array<[string, Item[]]> = [
    ['quantidade 0', [{ nome_item: bebida.name, quantidade: 0 }]],
    ['quantidade negativa', [{ nome_item: bebida.name, quantidade: -1 }]],
    ['quantidade quebrada', [{ nome_item: bebida.name, quantidade: 1.5 }]],
    ['adicional negativo', [{ ...itemValido, adicionais: [{ nome_adicional: acrescimo.name, quantidade: -1 }] }]],
    ['pedido sem itens', []],
  ];
  for (const [nome, itens] of invalidos) {
    await caso(`${nome} é recusado e o modelo recebe o motivo`, async () => {
      itensDoModelo = itens;
      const phone = novoTelefone();
      await entregar(mensagem(phone));
      const pedidos = await pedidosDe(phone);
      assert.strictEqual(pedidos.length, 0, `pedido criado com total ${pedidos[0]?.total}`);
      assert.strictEqual(resultadosDaTool[0]?.sucesso, false);
      assert.match(resultadosDaTool[0]?.erro ?? '', /quantidade|pelo menos um item/i);
    });
  }

  await caso('dois clientes do bot na última unidade: só um leva', async () => {
    itensDoModelo = [{ nome_item: bebida.name, quantidade: 1 }];
    await prisma.menuItem.update({ where: { id: bebida.id }, data: { stock: 1 } });
    const clientes = [novoTelefone(), novoTelefone()];
    try {
      await Promise.all(clientes.map((phone) => entregar(mensagem(phone))));
      const pedidos = (await Promise.all(clientes.map(pedidosDe))).flat();
      assert.strictEqual(pedidos.length, 1, `${pedidos.length} pedidos criados`);
      assert.strictEqual(enviosWhatsapp, 2, 'os dois precisam de resposta');
      assert.match(resultadosDaTool.find((r) => !r.sucesso)?.erro ?? '', /esgotar/);
    } finally {
      await prisma.menuItem.update({ where: { id: bebida.id }, data: { stock: null } });
    }
  });

  await prisma.$disconnect();
  if (falhas.length > 0) {
    console.error(`webhookPedido.selfcheck: ${falhas.length} falha(s)`);
    process.exit(1);
  }
  console.log('webhookPedido.selfcheck: OK');
  process.exit(0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
