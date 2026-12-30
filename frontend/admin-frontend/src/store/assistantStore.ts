import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { apiClient } from '@/lib/axios';

export interface AssistantMessage {
  role: 'user' | 'assistant';
  content: string;
}

interface AssistantState {
  messages: AssistantMessage[];
  open: boolean;
  loading: boolean;
  setOpen: (open: boolean) => void;
  toggleOpen: () => void;
  sendMessage: (text: string) => Promise<void>;
  clearMessages: () => void;
}

export const useAssistantStore = create<AssistantState>()(
  persist(
    (set, get) => ({
      messages: [],
      open: false,
      loading: false,
      setOpen: (open) => set({ open }),
      toggleOpen: () => set((s) => ({ open: !s.open })),
      clearMessages: () => set({ messages: [], loading: false }),
      sendMessage: async (text: string) => {
        const trimmed = text.trim();
        if (!trimmed || get().loading) return;

        set((s) => ({
          messages: [...s.messages, { role: 'user', content: trimmed }],
          loading: true,
        }));

        try {
          const { data } = await apiClient.post('/ai/assistant/chat', {
            message: trimmed,
          });
          set((s) => ({
            messages: [
              ...s.messages,
              { role: 'assistant', content: data.reply || 'No response.' },
            ],
            loading: false,
          }));
        } catch {
          set((s) => ({
            messages: [
              ...s.messages,
              {
                role: 'assistant',
                content: 'Unable to reach AI Assistant right now. Please try again.',
              },
            ],
            loading: false,
          }));
        }
      },
    }),
    {
      name: 'sms-role-assistant-chat',
      partialize: (state) => ({
        messages: state.messages,
        open: state.open,
      }),
    }
  )
);
