// Trava dos self-checks de integração: eles gravam e alteram dados, então só
// rodam em banco local com "test" no nome. Importar ANTES de qualquer módulo
// que leia env.ts.
export function assertTestDatabase(): void {
  const url = new URL(process.env.DATABASE_URL ?? 'postgresql://ausente/ausente');
  if (!['localhost', '127.0.0.1'].includes(url.hostname) || !/test/i.test(url.pathname)) {
    console.error('Recusado: DATABASE_URL precisa ser um banco local com "test" no nome.');
    process.exit(1);
  }
}
