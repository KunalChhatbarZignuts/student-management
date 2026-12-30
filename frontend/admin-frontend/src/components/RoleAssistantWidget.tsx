'use client';

import React, { useState } from 'react';
import { usePathname } from 'next/navigation';
import {
  Box,
  Fab,
  Paper,
  Typography,
  IconButton,
  TextField,
  Button,
  Chip,
  CircularProgress,
} from '@mui/material';
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome';
import CloseIcon from '@mui/icons-material/Close';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import SendIcon from '@mui/icons-material/Send';
import { useAuthStore } from '@/store/authStore';
import { useAssistantStore } from '@/store/assistantStore';

interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
}

const ROLE_PROMPTS: Record<string, string[]> = {
  super_admin: ['Summarize today’s attendance', 'How to check pending fee dues?'],
  admin: ['Draft a parent notice for holiday', 'How to manage section transfers?'],
  teacher: ['Suggest a quick 10-min quiz idea', 'Tips for improving class attendance'],
};

export default function RoleAssistantWidget() {
  const pathname = usePathname();
  const { messages, open, loading, setOpen, toggleOpen, sendMessage, clearMessages } =
    useAssistantStore();
  const [input, setInput] = useState('');

  if (pathname?.startsWith('/login')) {
    return null;
  }

  const role = useAuthStore((s) => s.user?.role) || 'admin';
  const quickPrompts = ROLE_PROMPTS[role] || ROLE_PROMPTS.admin;

  const handleSend = async (text: string) => {
    if (!text.trim() || loading) return;
    setInput('');
    await sendMessage(text);
  };

  return (
    <>
      {open && (
        <Paper
          elevation={8}
          sx={{
            position: 'fixed',
            bottom: 88,
            right: 24,
            width: 360,
            maxWidth: 'calc(100vw - 32px)',
            height: 460,
            display: 'flex',
            flexDirection: 'column',
            zIndex: 1300,
            borderRadius: 3,
            overflow: 'hidden',
          }}
        >
          <Box
            sx={{
              p: 1.5,
              bgcolor: 'primary.main',
              color: 'primary.contrastText',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
            }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <AutoAwesomeIcon fontSize="small" />
              <Typography variant="subtitle2" fontWeight={600}>
                AI Assistant ({role.replace('_', ' ')})
              </Typography>
            </Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              {messages.length > 0 && (
                <IconButton
                  size="small"
                  color="inherit"
                  onClick={clearMessages}
                  aria-label="Clear chat history"
                  title="Clear chat history"
                >
                  <DeleteOutlineIcon fontSize="small" />
                </IconButton>
              )}
              <IconButton
                size="small"
                color="inherit"
                onClick={() => setOpen(false)}
                aria-label="Close AI Assistant"
              >
                <CloseIcon fontSize="small" />
              </IconButton>
            </Box>
          </Box>

          <Box sx={{ flex: 1, p: 1.5, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 1 }}>
            {messages.length === 0 && (
              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                <Typography variant="body2" color="text.secondary">
                  Ask anything about school operations, attendance, or teaching:
                </Typography>
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75 }}>
                  {quickPrompts.map((p) => (
                    <Chip
                      key={p}
                      label={p}
                      size="small"
                      onClick={() => handleSend(p)}
                      clickable
                    />
                  ))}
                </Box>
              </Box>
            )}

            {messages.map((m, idx) => (
              <Box
                key={idx}
                sx={{
                  alignSelf: m.role === 'user' ? 'flex-end' : 'flex-start',
                  bgcolor: m.role === 'user' ? 'primary.main' : 'grey.100',
                  color: m.role === 'user' ? 'primary.contrastText' : 'text.primary',
                  px: 1.5,
                  py: 1,
                  borderRadius: 2,
                  maxWidth: '85%',
                  fontSize: '0.875rem',
                  whiteSpace: 'pre-wrap',
                }}
              >
                {m.content}
              </Box>
            ))}

            {loading && (
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, color: 'text.secondary' }}>
                <CircularProgress size={16} />
                <Typography variant="caption">Thinking...</Typography>
              </Box>
            )}
          </Box>

          <Box
            component="form"
            onSubmit={(e) => {
              e.preventDefault();
              handleSend(input);
            }}
            sx={{ p: 1, borderTop: 1, borderColor: 'divider', display: 'flex', gap: 1 }}
          >
            <TextField
              size="small"
              fullWidth
              placeholder="Ask AI Assistant..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={loading}
            />
            <Button
              type="submit"
              variant="contained"
              size="small"
              disabled={loading || !input.trim()}
              sx={{ minWidth: 40, px: 1 }}
            >
              <SendIcon fontSize="small" />
            </Button>
          </Box>
        </Paper>
      )}

      <Fab
        color="primary"
        aria-label="Open AI Assistant"
        onClick={toggleOpen}
        sx={{ position: 'fixed', bottom: 24, right: 24, zIndex: 1300 }}
      >
        <AutoAwesomeIcon />
      </Fab>
    </>
  );
}
