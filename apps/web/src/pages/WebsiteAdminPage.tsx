import { Alert, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Navigate } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthProvider'
import { PageHeader } from '../components/PageHeader'
import { ErrorState, LoadingState } from '../components/States'

interface LinkRow { id: string; name: string; prefix: string; status: string; use_count: number; max_uses: number | null; created_at: string; expires_at: string | null; last_used_at: string | null }
interface Website { environment: string; affects_production: boolean; visibility: 'public' | 'private' | 'local'; maintenance: boolean; message: string; maintenance_message: string; links: LinkRow[]; addresses: { local_production: string; development: string; public_domain: string } }
interface Connectivity { configured_mode: string; local_app: boolean; database: string; internet: boolean; cloudflare: { state: string; running?: boolean }; github: { configured: boolean; verified: boolean; reason?: string }; domain: { checked: boolean; reason?: string; addresses?: string[]; error?: string }; published_version: string | null; published_origin: string | null; deploy_enabled: boolean; checked_at: string; last_successful_check: string | null }

export function WebsiteAdminPage() {
  const { user } = useAuth()
  const client = useQueryClient()
  const [password, setPassword] = useState('')
  const [created, setCreated] = useState('')
  const [confirmMode, setConfirmMode] = useState<'public' | 'private' | 'local' | null>(null)
  const query = useQuery({ queryKey: ['platform-website'], enabled: !!user?.is_platform_admin, queryFn: async () => (await api.get<Website>('/platform/website')).data })
  const connectivity = useQuery({ queryKey: ['platform-connectivity'], enabled: !!user?.is_platform_admin, queryFn: async () => (await api.get<Connectivity>('/platform/website/connectivity')).data })
  const visibility = useMutation({
    mutationFn: (mode: 'public' | 'private' | 'local') => api.patch('/platform/website/visibility', { mode, password }),
    onSuccess: async () => { setConfirmMode(null); setPassword(''); await client.invalidateQueries({ queryKey: ['platform-website'] }); await client.invalidateQueries({ queryKey: ['access-gate'] }) },
  })
  const maintenance = useMutation({
    mutationFn: (enabled: boolean) => api.patch('/platform/website/maintenance', { enabled, password, message: query.data?.maintenance_message ?? '' }),
    onSuccess: async () => { setPassword(''); await client.invalidateQueries({ queryKey: ['platform-website'] }) },
  })
  const create = useMutation({
    mutationFn: () => api.post<{ url: string }>('/platform/access-links', { name: 'Private invitation' }),
    onSuccess: (response) => setCreated(response.data.url),
  })
  const revoke = useMutation({
    mutationFn: (id: string) => api.post(`/platform/access-links/${id}/revoke`),
    onSuccess: async () => client.invalidateQueries({ queryKey: ['platform-website'] }),
  })
  if (!user?.is_platform_admin) return <Navigate to="/dashboard" replace />
  if (query.isLoading) return <LoadingState />
  if (query.isError || !query.data) return <ErrorState />
  const data = query.data
  return (
    <Stack spacing={2}>
      <PageHeader title="Website & Domain" subtitle="Visibility is separate from publishing. Changing it does not deploy code." />
      <Alert severity={data.affects_production ? 'warning' : 'info'}>{data.affects_production ? 'This is the production environment. Changes apply to syncora.life.' : 'This is the development environment. Changes stay on localhost and do not affect syncora.life.'}</Alert>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }}>
          <Typography sx={{ flex: 1 }}>Operating mode</Typography>
          <Chip label={data.visibility} color={data.visibility === 'public' ? 'success' : data.visibility === 'local' ? 'default' : 'warning'} />
          {(['public', 'private', 'local'] as const).filter((mode) => mode !== data.visibility).map((mode) => <Button key={mode} variant={mode === 'local' ? 'outlined' : 'contained'} onClick={() => setConfirmMode(mode)}>{mode === 'public' ? 'Public' : mode === 'private' ? 'Private' : 'Local only'}</Button>)}
        </Stack>
        <Typography color="text.secondary" sx={{ mt: 1 }}>{data.message}</Typography>
        <Typography sx={{ mt: 1 }}>Local production {data.addresses.local_production}. Development {data.addresses.development}. Public domain {data.addresses.public_domain}.</Typography>
        {connectivity.data && <Typography color="text.secondary">Local app {connectivity.data.local_app ? 'listening' : 'not listening'}. Database {connectivity.data.database}. Internet {connectivity.data.internet ? 'reachable' : 'unavailable'}. Cloudflare {connectivity.data.cloudflare.state}. GitHub {connectivity.data.github.verified ? 'verified' : connectivity.data.github.configured ? 'configured, not verified' : 'not configured'}. Domain {connectivity.data.domain.checked ? (connectivity.data.domain.addresses?.join(', ') || connectivity.data.domain.error) : connectivity.data.domain.reason}. Published {connectivity.data.published_version || 'none'}{connectivity.data.published_origin ? ` (${connectivity.data.published_origin})` : ''}. Last successful local check {connectivity.data.last_successful_check || 'none'}. Checked {connectivity.data.checked_at}.</Typography>}
      </Paper>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }}>
          <Typography sx={{ flex: 1 }}>Maintenance mode</Typography>
          <Chip label={data.maintenance ? 'On' : 'Off'} />
          <TextField size="small" type="password" label="Password" value={password} onChange={(event) => setPassword(event.target.value)} />
          <Button disabled={!password || maintenance.isPending} onClick={() => maintenance.mutate(!data.maintenance)}>{data.maintenance ? 'End maintenance' : 'Start maintenance'}</Button>
        </Stack>
      </Paper>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 1 }}>
          <Typography variant="h6">Private access links</Typography>
          <Button variant="contained" onClick={() => create.mutate()}>Create link</Button>
        </Stack>
        {created && <Alert severity="success" sx={{ mb: 1 }}>Copy this link now. It will not be shown again. {created}</Alert>}
        <Table size="small">
          <TableHead><TableRow><TableCell>Name</TableCell><TableCell>Prefix</TableCell><TableCell>Status</TableCell><TableCell>Uses</TableCell><TableCell /></TableRow></TableHead>
          <TableBody>
            {data.links.map((link) => (
              <TableRow key={link.id}>
                <TableCell>{link.name}</TableCell>
                <TableCell>{link.prefix}…</TableCell>
                <TableCell>{link.status}</TableCell>
                <TableCell>{link.use_count}{link.max_uses ? ` / ${link.max_uses}` : ''}</TableCell>
                <TableCell>{link.status !== 'revoked' && <Button size="small" onClick={() => revoke.mutate(link.id)}>Revoke</Button>}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Paper>
      <Dialog open={!!confirmMode} onClose={() => setConfirmMode(null)}>
        <DialogTitle>{confirmMode === 'local' ? 'Switch to local only?' : confirmMode === 'private' ? 'Switch to private access?' : 'Make the website public?'}</DialogTitle>
        <DialogContent>
          <Typography sx={{ mb: 2 }}>{confirmMode === 'local' ? 'External host names are refused. Syncora keeps running at http://127.0.0.1:8700 with the same production data. The domain and tunnel are not required, and nothing is deleted.' : confirmMode === 'private' ? 'Visitors without an invitation will lose access, including people who are already signed in. Platform administrators keep access. The server and domain stay online.' : 'Anyone on the internet will be able to open the login page. Organization data stays behind authentication.'}</Typography>
          <TextField type="password" label="Confirm with your password" value={password} onChange={(event) => setPassword(event.target.value)} fullWidth />
          {visibility.isError && <Typography color="error" sx={{ mt: 1 }}>The change was not saved.</Typography>}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmMode(null)}>Cancel</Button>
          <Button variant="contained" disabled={!password || visibility.isPending} onClick={() => confirmMode && visibility.mutate(confirmMode)}>Confirm</Button>
        </DialogActions>
      </Dialog>
    </Stack>
  )
}
