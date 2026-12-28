import { useState } from 'react';
import { Modal } from '../ui/Modal';
import { useCatalogStore } from '../../stores/useCatalogStore';
import { api } from '../../services/api';
import type { MenuItem } from '../../types';

interface AvailabilityToggleModalProps {
  open: boolean;
  onClose: () => void;
}

export function AvailabilityToggleModal({ open, onClose }: AvailabilityToggleModalProps) {
  const menuItems = useCatalogStore((s) => s.menuItems);
  const updateMenuItemAvailability = useCatalogStore((s) => s.updateMenuItemAvailability);
  const [error, setError] = useState<string | null>(null);

  const handleToggle = async (id: number, current: boolean) => {
    setError(null);
    updateMenuItemAvailability(id, !current);
    try {
      const { data } = await api.patch<MenuItem>(`/menu/${id}/availability`, { available: !current });
      // Ligar a chave não cria unidade: com estoque zerado o item continua
      // esgotado, e sem este aviso o botão pareceria quebrado.
      if (data.available && data.stock === 0) {
        updateMenuItemAvailability(id, false);
        setError(`O estoque de '${data.name}' está zerado. O administrador precisa repor a quantidade no Cardápio.`);
      }
    } catch (err: any) {
      updateMenuItemAvailability(id, current);
      setError(err.response?.data?.error || 'Erro ao atualizar disponibilidade.');
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Disponibilidade do cardápio">
      {error && <p role="alert" className="mb-3 rounded-lg bg-red-950/40 border border-red-900/60 p-3 text-sm text-red-300">{error}</p>}
      <div className="flex flex-col gap-2 max-h-[60vh] overflow-y-auto">
        {menuItems.filter((i) => !i.archived).map((item) => (
          <button key={item.id} onClick={() => handleToggle(item.id, item.available)} className={`flex items-center justify-between rounded-xl p-3 text-left transition-colors ${item.available ? 'bg-neutral-900/50 border border-neutral-850' : 'bg-red-950/30 border border-red-900/40'}`}>
            <span className="text-sm text-white">{item.name}</span>
            <span className={`text-xs font-mono font-bold uppercase ${item.available ? 'text-emerald-400' : 'text-red-400'}`}>{item.available ? 'Disponível' : 'Esgotado'}</span>
          </button>
        ))}
      </div>
    </Modal>
  );
}
