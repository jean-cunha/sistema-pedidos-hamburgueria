-- AlterTable
ALTER TABLE "orders" ADD COLUMN     "whatsapp_message_id" INTEGER;

-- CreateTable
CREATE TABLE "whatsapp_turns" (
    "conversation_id" INTEGER NOT NULL,
    "first_message_id" INTEGER NOT NULL,
    "last_message_id" INTEGER NOT NULL,
    "phone_number_id" TEXT,
    "previous_message_at" TIMESTAMP(3),
    "reply_text" TEXT,
    "reply_up_to_id" INTEGER,
    "attempts" INTEGER NOT NULL DEFAULT 0,
    "run_at" TIMESTAMP(3) NOT NULL,
    "lease_token" TEXT,
    "lease_until" TIMESTAMP(3),

    CONSTRAINT "whatsapp_turns_pkey" PRIMARY KEY ("conversation_id")
);

-- CreateIndex
CREATE INDEX "whatsapp_turns_run_at_idx" ON "whatsapp_turns"("run_at");

-- CreateIndex
CREATE UNIQUE INDEX "orders_whatsapp_message_id_key" ON "orders"("whatsapp_message_id");

-- AddForeignKey
ALTER TABLE "orders" ADD CONSTRAINT "orders_whatsapp_message_id_fkey" FOREIGN KEY ("whatsapp_message_id") REFERENCES "whatsapp_messages"("id") ON DELETE SET NULL ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "whatsapp_turns" ADD CONSTRAINT "whatsapp_turns_conversation_id_fkey" FOREIGN KEY ("conversation_id") REFERENCES "whatsapp_conversations"("id") ON DELETE CASCADE ON UPDATE CASCADE;
