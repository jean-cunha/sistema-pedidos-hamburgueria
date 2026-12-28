import { create } from 'zustand';
import { api } from '../services/api';
import type { Order } from '../types';

interface OrdersState {
  orders: Order[];
  isLoading: boolean;
  error: string | null;
  fetchOrders: (query?: Record<string, string>) => Promise<void>;
  upsertOrder: (order: Order) => void;
  patchOrder: (orderId: number, patch: Partial<Order>) => void;
}

// Evento de socket que chega ENQUANTO a busca está em andamento: a resposta
// pode ter sido lida do banco antes dele, e trocar a lista inteira apagaria da
// tela um pedido que acabou de entrar. Por isso os eventos desse intervalo são
// guardados e reaplicados por cima da resposta.
type OrdersChange = (orders: Order[]) => Order[];
let latestFetch = 0;
let changesDuringFetch: OrdersChange[] | null = null; // null = nenhuma busca em andamento

export const useOrdersStore = create<OrdersState>((set) => {
  const applyChange = (change: OrdersChange) => {
    changesDuringFetch?.push(change);
    set((state) => ({ orders: change(state.orders) }));
  };

  return {
    orders: [],
    isLoading: false,
    error: null,

    fetchOrders: async (query = {}) => {
      const thisFetch = ++latestFetch;
      const changes: OrdersChange[] = [];
      changesDuringFetch = changes;
      set({ isLoading: true, error: null });
      try {
        const params = new URLSearchParams(query).toString();
        const { data } = await api.get(`/orders${params ? `?${params}` : ''}`);
        if (thisFetch !== latestFetch) return; // já existe busca mais nova
        changesDuringFetch = null;
        set({ orders: changes.reduce((orders, change) => change(orders), data as Order[]), isLoading: false });
      } catch (err: any) {
        if (thisFetch !== latestFetch) return;
        changesDuringFetch = null;
        set({ error: err.response?.data?.error || 'Erro ao carregar pedidos.', isLoading: false });
      }
    },

    upsertOrder: (order) =>
      applyChange((orders) =>
        orders.some((o) => o.id === order.id) ? orders.map((o) => (o.id === order.id ? order : o)) : [...orders, order],
      ),

    patchOrder: (orderId, patch) =>
      applyChange((orders) => orders.map((o) => (o.id === orderId ? { ...o, ...patch } : o))),
  };
});
