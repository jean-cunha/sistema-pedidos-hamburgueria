-- AlterTable
ALTER TABLE "menu_items" ADD COLUMN     "stock" INTEGER;

-- CreateTable
CREATE TABLE "stock_reservations" (
    "order_id" INTEGER NOT NULL,
    "menu_item_id" INTEGER NOT NULL,
    "quantity" INTEGER NOT NULL,

    CONSTRAINT "stock_reservations_pkey" PRIMARY KEY ("order_id","menu_item_id")
);

-- CreateIndex
CREATE INDEX "stock_reservations_menu_item_id_idx" ON "stock_reservations"("menu_item_id");

-- AddForeignKey
ALTER TABLE "stock_reservations" ADD CONSTRAINT "stock_reservations_order_id_fkey" FOREIGN KEY ("order_id") REFERENCES "orders"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "stock_reservations" ADD CONSTRAINT "stock_reservations_menu_item_id_fkey" FOREIGN KEY ("menu_item_id") REFERENCES "menu_items"("id") ON DELETE RESTRICT ON UPDATE CASCADE;


-- Última barreira contra estoque negativo. O Prisma não declara CHECK no
-- schema, então ela só existe aqui.
ALTER TABLE "menu_items" ADD CONSTRAINT "menu_items_stock_nao_negativo" CHECK ("stock" >= 0);
