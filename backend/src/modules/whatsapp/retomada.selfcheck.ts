// Self-check de QUEDA: precisa de um Postgres de TESTE com migrations e seed
// aplicados. Dentro de backend/:
//
//   DATABASE_URL="postgresql://.../pedidos_teste" \
//     npx tsx src/modules/whatsapp/retomada.selfcheck.ts [filtro do nome do caso]
//
// Sobe o servidor num processo separado e o mata com SIGKILL (sem chance de se
// despedir, como numa falta de energia) em cada etapa do atendimento. OpenAI e
// Graph API são servidores locais deste teste. O que tem que valer sempre:
// nenhum pedido perdido, nenhum pedido repetido, nenhum cliente sem resposta.
import assert from 'node:assert';
import crypto from 'node:crypto';
import { spawn, type ChildProcess } from 'node:child_process';
import { createServer, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import { assertTestDatabase } from '../../utils/selfcheckDb';

assertTestDatabase();

const APP_SECRET = 'segredo-de-teste';
const PORT = process.env.SELFCHECK_PORT ?? '3998';
const webhookDe = (port: string) => `http://127.0.0.1:${port}/api/webhook/whatsapp`;
const CLIENTES_CAOS = 40;
const QUEDAS_CAOS = 8;

const dormir = (ms: number) => new Promise((r) => setTimeout(r, ms));
async function ate(condicao: () => boolean | Promise<boolean>, limiteMs: number): Promise<boolean> {
  const fim = Date.now() + limiteMs;
  while (Date.now() < fim) {
    if (await condicao()) return true;
    await dormir(50);
  }
  return false;
}

// --- OpenAI e WhatsApp de mentira -----------------------------------------
type Etapa = 'ia-decidindo' | 'ia-pos-pedido' | 'envio';
let aoChegar: (etapa: Etapa) => 'ok' | 'erro' | 'sem-resposta' = () => 'ok';
let nomeDoItem = '';
const entregues: Array<{ to: string; body: string; em: number }> = [];
const quedasEm: number[] = [];

function responderIA(messages: Array<{ role: string; content: string }>) {
  const ultima = messages[messages.length - 1];
  if (ultima.role === 'tool') {
    const r = JSON.parse(ultima.content);
    return { content: r.sucesso ? `Pedido nº ${r.numero_pedido} confirmado!` : `Não deu: ${r.erro}` };
  }
  const cancelar = /cancela o pedido (\d+)/.exec(ultima.content);
  if (cancelar) {
    const args = { numero_pedido: Number(cancelar[1]), motivo: 'desistiu' };
    return { content: null, tool_calls: [{ id: 'call_1', type: 'function', function: { name: 'cancelar_pedido_ativo', arguments: JSON.stringify(args) } }] };
  }
  if (/guaraná/.test(ultima.content)) return { content: 'Tem guaraná sim!' };
  const jaConfirmou = messages.some((m) => m.role === 'assistant' && /confirmado/.test(m.content ?? ''));
  const confirmou = messages.some((m) => m.role === 'user' && /pode fechar/.test(m.content));
  if (!confirmou || jaConfirmou) return { content: 'Oi! O que vai ser hoje?' };
  const args = {
    tipo: 'RETIRADA', nome_cliente: 'Cliente Teste', bairro: null, endereco: null,
    itens: [{ nome_item: nomeDoItem, quantidade: 1, escolha_obrigatoria: null, adicionais: [], observacoes: null }],
    forma_pagamento: 'PIX', valor_pago_dinheiro: null, bairro_confirmado_pelo_cliente: null, cliente_confirmou_resumo: true,
  };
  return { content: null, tool_calls: [{ id: 'call_1', type: 'function', function: { name: 'criar_pedido', arguments: JSON.stringify(args) } }] };
}

const falso = createServer((req, res: ServerResponse) => {
  let corpo = '';
  req.on('data', (c) => { corpo += c; });
  req.on('end', async () => {
    const json = JSON.parse(corpo);
    const envio = req.url!.startsWith('/graph');
    const etapa: Etapa = envio ? 'envio' : json.messages.at(-1).role === 'tool' ? 'ia-pos-pedido' : 'ia-decidindo';
    const acao = aoChegar(etapa);
    if (acao === 'erro') { res.writeHead(500).end('{"error":"fora do ar"}'); return; }
    // A partir daqui o WhatsApp "aceitou": o cliente recebeu, mesmo que o
    // nosso servidor morra sem ficar sabendo.
    if (envio) entregues.push({ to: json.to, body: json.text.body, em: Date.now() });
    if (acao === 'sem-resposta') return;
    await dormir(30);
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify(envio
      ? { messages: [{ id: `wamid.out.${crypto.randomUUID()}` }] }
      : { choices: [{ message: { role: 'assistant', ...responderIA(json.messages) } }] }));
  });
});

// --- Servidor de verdade, em outro processo -------------------------------
let servidor: ChildProcess | null = null;
async function subir(port: string): Promise<ChildProcess> {
  const base = `http://127.0.0.1:${(falso.address() as AddressInfo).port}`;
  const processo = spawn(process.execPath, ['--import', 'tsx', 'src/server.ts'], {
    stdio: process.env.SELFCHECK_VERBOSE ? 'inherit' : 'ignore',
    env: {
      ...process.env,
      NODE_ENV: 'test', PORT: port, JWT_SECRET: 'segredo-de-teste-jwt',
      META_APP_SECRET: APP_SECRET, META_ACCESS_TOKEN: 'token-de-teste', META_PHONE_NUMBER_ID: '000000',
      META_GRAPH_BASE_URL: `${base}/graph`, OPENAI_BASE_URL: `${base}/v1`,
      OPENAI_API_KEY: 'chave-de-teste', OPENAI_MODEL: 'modelo-de-teste',
      // Só para o teste não esperar os prazos de produção.
      WHATSAPP_LEASE_MS: '1200', WHATSAPP_RETRY_BASE_MS: '150',
    },
  });
  const subiu = await ate(() => fetch(webhookDe(port)).then(() => true, () => false), 15_000);
  assert.ok(subiu, 'servidor não subiu');
  return processo;
}
async function ligar(): Promise<void> {
  servidor = await subir(PORT);
}
async function derrubar(): Promise<void> {
  const alvo = servidor;
  servidor = null;
  if (!alvo || alvo.exitCode !== null || alvo.signalCode) return;
  const saiu = new Promise((r) => alvo.once('exit', r));
  alvo.kill('SIGKILL');
  quedasEm.push(Date.now());
  await saiu;
}

// --- Cliente e Meta -------------------------------------------------------
const novoTelefone = () => `5531${crypto.randomInt(900_000_000, 999_999_999)}`;
// Igual ao Meta: sem 200, entrega de novo.
async function mandar(from: string, texto: string, quando = Date.now(), port = PORT): Promise<void> {
  const message = { from, id: `wamid.in.${crypto.randomUUID()}`, type: 'text', timestamp: String(Math.floor(quando / 1000)), text: { body: texto } };
  const raw = JSON.stringify({ entry: [{ changes: [{ field: 'messages', value: { messages: [message] } }] }] });
  const assinatura = 'sha256=' + crypto.createHmac('sha256', APP_SECRET).update(raw).digest('hex');
  const ok = await ate(() => fetch(webhookDe(port), {
    method: 'POST', body: raw, headers: { 'Content-Type': 'application/json', 'X-Hub-Signature-256': assinatura },
  }).then((r) => r.status === 200, () => false), 30_000);
  assert.ok(ok, 'webhook nunca foi aceito');
}
const filtro = process.argv[2] ?? '';
const recebidasPor = (phone: string) => entregues.filter((e) => e.to === phone);

async function main() {
  const { prisma } = await import('../../config/prisma');
  await new Promise<void>((r) => falso.listen(0, '127.0.0.1', r));

  await prisma.systemConfig.update({ where: { id: 1 }, data: { trailerOpen: true, scheduledCloseAt: new Date(Date.now() + 60 * 60_000) } });
  const bebida = await prisma.menuItem.findFirstOrThrow({ where: { category: 'BEBIDAS', archived: false }, orderBy: { id: 'asc' } });
  nomeDoItem = bebida.name;
  await prisma.menuItem.update({ where: { id: bebida.id }, data: { available: true, stock: 10_000 } });
  const estoque = async () => (await prisma.menuItem.findUniqueOrThrow({ where: { id: bebida.id } })).stock!;
  const pedidosDe = (phone: string) => prisma.order.findMany({ where: { customerPhone: { endsWith: phone.slice(-8) } } });
  const conversaDe = (phone: string) => prisma.whatsappConversation.findUniqueOrThrow({ where: { phone } });
  await ligar();

  const falhas: string[] = [];
  async function caso(nome: string, fn: () => Promise<string | void>) {
    if (!new RegExp(filtro).test(nome)) return;
    aoChegar = () => 'ok';
    try {
      if (!servidor) await ligar();
      const detalhe = await fn();
      console.log(`ok     ${nome}${detalhe ? ` (${detalhe})` : ''}`);
    } catch (err) {
      falhas.push(nome);
      console.log(`FALHOU ${nome}: ${(err as Error).message.split('\n')[0]}`);
    }
  }

  // Um cliente confirma, o servidor morre na etapa, volta, e tudo tem que fechar.
  async function quedaNaEtapa(etapa: Etapa | 'apos-200') {
    const phone = novoTelefone();
    const antes = await estoque();
    let morreu: Promise<void> | null = null;
    aoChegar = (e) => {
      if (e !== etapa || morreu) return 'ok';
      morreu = derrubar();
      return 'sem-resposta';
    };
    await mandar(phone, 'sim, pode fechar');
    if (etapa === 'apos-200') morreu = derrubar();
    assert.ok(await ate(() => morreu !== null, 8000), 'a etapa nunca aconteceu');
    await morreu;
    const antesDeVoltar = recebidasPor(phone).length;
    await ligar();
    await ate(async () => recebidasPor(phone).length > antesDeVoltar, 6000);
    await dormir(400); // tempo de uma repetição indevida aparecer
    const pedidos = await pedidosDe(phone);
    const respostas = recebidasPor(phone);
    assert.strictEqual(pedidos.length, 1, `${pedidos.length} pedidos`);
    assert.ok(respostas.length > 0, 'cliente ficou sem resposta');
    assert.ok(respostas.every((r) => r.body.includes(`${pedidos[0].id}`)), `resposta sem o número do pedido: ${respostas.at(-1)?.body}`);
    assert.ok(respostas.length <= (etapa === 'envio' ? 2 : 1), `${respostas.length} respostas`);
    assert.strictEqual(await estoque(), antes - 1, 'estoque baixado errado');
  }

  await caso('queda logo depois do 200 ao WhatsApp', () => quedaNaEtapa('apos-200'));
  await caso('queda enquanto a IA pensa', () => quedaNaEtapa('ia-decidindo'));
  await caso('queda com o pedido já criado, antes de confirmar', () => quedaNaEtapa('ia-pos-pedido'));
  await caso('queda no envio da resposta', () => quedaNaEtapa('envio'));

  await caso('queda com o cancelamento já feito: cliente é avisado', async () => {
    const phone = novoTelefone();
    await mandar(phone, 'sim, pode fechar');
    await ate(() => recebidasPor(phone).length > 0, 5000);
    const [pedido] = await pedidosDe(phone);
    let morreu: Promise<void> | null = null;
    aoChegar = (e) => {
      if (e !== 'ia-pos-pedido' || morreu) return 'ok';
      morreu = derrubar();
      return 'sem-resposta';
    };
    await mandar(phone, `cancela o pedido ${pedido.id}`);
    assert.ok(await ate(() => morreu !== null, 8000), 'a etapa nunca aconteceu');
    await morreu;
    await ligar();
    await ate(() => recebidasPor(phone).length > 1, 6000);
    assert.match(recebidasPor(phone)[1]?.body ?? '', new RegExp(`${pedido.id}.*cancelado`), 'cliente não soube do cancelamento');
  });

  await caso('mensagem nova enquanto a confirmação não sai: as duas são atendidas', async () => {
    const phone = novoTelefone();
    let recusas = 0;
    aoChegar = (e) => (e === 'envio' && recusas++ < 2 ? 'erro' : 'ok');
    await mandar(phone, 'sim, pode fechar');
    await ate(() => recusas > 0, 5000);
    await mandar(phone, 'e tem guaraná?');
    await ate(() => recebidasPor(phone).length > 1, 8000);
    const corpos = recebidasPor(phone).map((r) => r.body);
    assert.strictEqual((await pedidosDe(phone)).length, 1);
    assert.strictEqual(corpos.length, 2, `${corpos.length} respostas: ${corpos.join(' | ')}`);
    assert.match(corpos[0], /confirmado/);
    assert.match(corpos[1], /guaraná/);
  });

  await caso('OpenAI falha com o pedido já criado: confirma assim mesmo', async () => {
    const phone = novoTelefone();
    aoChegar = (e) => (e === 'ia-pos-pedido' ? 'erro' : 'ok');
    await mandar(phone, 'sim, pode fechar');
    await ate(() => recebidasPor(phone).length > 0, 5000);
    const pedidos = await pedidosDe(phone);
    assert.strictEqual(pedidos.length, 1, `${pedidos.length} pedidos`);
    assert.match(recebidasPor(phone)[0]?.body ?? '', new RegExp(`${pedidos[0].id}`), 'cliente não soube do pedido');
  });

  await caso('WhatsApp fora do ar por 2 tentativas: 1 pedido, 1 confirmação', async () => {
    const phone = novoTelefone();
    let recusas = 0;
    aoChegar = (e) => (e === 'envio' && recusas++ < 2 ? 'erro' : 'ok');
    await mandar(phone, 'sim, pode fechar');
    await ate(() => recebidasPor(phone).length > 0, 6000);
    await dormir(400);
    const pedidos = await pedidosDe(phone);
    assert.strictEqual(pedidos.length, 1, `${pedidos.length} pedidos`);
    assert.strictEqual(recebidasPor(phone).length, 1, `${recebidasPor(phone).length} respostas`);
    assert.match(recebidasPor(phone)[0].body, new RegExp(`${pedidos[0].id}`), 'cliente não soube do pedido');
  });

  await caso('OpenAI fora do ar de vez: vai para a fila humana', async () => {
    const phone = novoTelefone();
    aoChegar = (e) => (e === 'envio' ? 'ok' : 'erro');
    await mandar(phone, 'sim, pode fechar');
    assert.ok(await ate(async () => (await conversaDe(phone)).botPaused, 25_000), 'ninguém da equipe foi avisado');
    assert.strictEqual((await pedidosDe(phone)).length, 0);
  });

  await caso('duas confirmações seguidas ("sim" + "pode fechar"): 1 pedido', async () => {
    const phone = novoTelefone();
    await Promise.all([mandar(phone, 'sim, pode fechar'), mandar(phone, 'pode fechar')]);
    await ate(() => recebidasPor(phone).length > 0, 5000);
    await dormir(800);
    const pedidos = await pedidosDe(phone);
    assert.strictEqual(pedidos.length, 1, `${pedidos.length} pedidos`);
  });

  await caso('confirmação de 2 horas atrás não vira pedido sozinha', async () => {
    const phone = novoTelefone();
    await mandar(phone, 'sim, pode fechar', Date.now() - 2 * 60 * 60_000);
    assert.ok(await ate(() => recebidasPor(phone).length > 0, 5000), 'cliente ficou sem resposta');
    assert.strictEqual((await pedidosDe(phone)).length, 0, 'criou pedido de mensagem velha');
  });

  await caso('dois servidores ligados juntos (deploy): ninguém é atendido em dobro', async () => {
    const outraPorta = String(Number(PORT) + 100);
    const outro = await subir(outraPorta);
    try {
      const clientes = Array.from({ length: 30 }, novoTelefone);
      await Promise.all(clientes.map((c, i) => mandar(c, 'sim, pode fechar', Date.now(), i % 2 ? PORT : outraPorta)));
      await ate(() => clientes.every((c) => recebidasPor(c).length > 0), 15_000);
      await dormir(1500); // mais que um ciclo dos dois
      for (const c of clientes) {
        assert.strictEqual((await pedidosDe(c)).length, 1, 'pedido perdido ou repetido');
        assert.strictEqual(recebidasPor(c).length, 1, 'resposta perdida ou repetida');
      }
    } finally {
      outro.kill('SIGKILL');
    }
  });

  await caso(`caos: ${CLIENTES_CAOS} clientes, ${QUEDAS_CAOS} quedas em momentos aleatórios`, async () => {
    const antes = await estoque();
    const clientes = Array.from({ length: CLIENTES_CAOS }, novoTelefone);
    let quedas = 0;
    const derrubador = (async () => {
      for (; quedas < QUEDAS_CAOS; quedas += 1) {
        await dormir(crypto.randomInt(60, 700));
        await derrubar();
        await ligar();
      }
    })();
    await Promise.all([derrubador, ...clientes.map(async (phone, i) => {
      await dormir(i * 250);
      await mandar(phone, 'sim, pode fechar');
    })]);
    await ate(() => clientes.every((c) => recebidasPor(c).length > 0), 12_000);
    await dormir(500);
    const porCliente = await Promise.all(clientes.map(async (c) => ({ pedidos: (await pedidosDe(c)).length, respostas: recebidasPor(c).length })));
    const semPedido = porCliente.filter((c) => c.pedidos === 0).length;
    const repetidos = porCliente.filter((c) => c.pedidos > 1).length;
    const semResposta = porCliente.filter((c) => c.respostas === 0).length;
    const respostaDupla = porCliente.filter((c) => c.respostas > 1).length;
    const resumo = `${semPedido} sem pedido, ${repetidos} com pedido repetido, ${semResposta} sem resposta, ${respostaDupla} com resposta repetida`;
    assert.ok(semPedido + repetidos + semResposta === 0, resumo);
    assert.strictEqual(await estoque(), antes - CLIENTES_CAOS, 'estoque não bate com os pedidos');
    // Repetir a RESPOSTA só é aceitável se a queda pegou o envio no ar: o
    // WhatsApp já tinha aceitado e o servidor morreu antes de anotar.
    for (const c of clientes) {
      for (const r of recebidasPor(c).slice(0, -1)) {
        const atraso = Math.min(...quedasEm.filter((q) => q >= r.em).map((q) => q - r.em));
        assert.ok(atraso < 300, `resposta repetida sem queda no envio (${atraso} ms)`);
      }
    }
    return resumo;
  });

  await derrubar();
  falso.close();
  await prisma.menuItem.update({ where: { id: bebida.id }, data: { stock: bebida.stock } });
  await prisma.$disconnect();
  if (falhas.length > 0) {
    console.error(`retomada.selfcheck: ${falhas.length} falha(s)`);
    process.exit(1);
  }
  console.log('retomada.selfcheck: OK');
  process.exit(0);
}

main().catch(async (err) => {
  console.error(err);
  await derrubar();
  process.exit(1);
});
