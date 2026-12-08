import { Box, Button, Paper, Stack, TextField, Typography } from '@mui/material'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { SyncoraLogo } from '../components/SyncoraBrand'

export function PrivateAccessPage({ mode = 'private' }: { mode?: 'private' | 'maintenance' | 'local' }) {
  const navigate = useNavigate()
  const client = useQueryClient()
  const [token, setToken] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('token') ?? '')
  const redeem = useMutation({
    mutationFn: () => api.post('/access/redeem', { token }),
    onSuccess: async () => {
      window.history.replaceState(null, '', '/login')
      await client.invalidateQueries({ queryKey: ['access-gate'] })
      navigate('/login', { replace: true })
    },
  })
  const title = mode === 'maintenance' ? 'Syncora is under maintenance' : mode === 'local' ? 'Local only' : 'Private access'
  const body = mode === 'maintenance'
    ? 'The published application is temporarily unavailable while an administrator finishes maintenance. Your address does not need to change.'
    : mode === 'local'
      ? 'Syncora is running on this computer only. Open http://127.0.0.1:8700 on this machine. The public domain is not being served.'
      : 'Syncora is currently operating in private access mode. An authorized invitation is required to access the platform.'
  return (
    <Box sx={{ minHeight: '100vh', display: 'grid', placeItems: 'center', p: 2 }}>
      <Paper variant="outlined" sx={{ p: { xs: 3, sm: 4 }, maxWidth: 520, width: '100%' }}>
        <Stack spacing={2}>
          <SyncoraLogo />
          <Typography variant="h5">{title}</Typography>
          <Typography color="text.secondary">{body}</Typography>
          {mode === 'private' && (
            <>
              <TextField label="Invitation" value={token} onChange={(event) => setToken(event.target.value)} fullWidth />
              {redeem.isError && <Typography color="error">This invitation is not valid.</Typography>}
              <Button variant="contained" disabled={!token.trim() || redeem.isPending} onClick={() => redeem.mutate()}>Continue</Button>
            </>
          )}
        </Stack>
      </Paper>
    </Box>
  )
}
