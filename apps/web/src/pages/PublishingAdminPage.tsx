import { Alert, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Paper, Stack, TextField, Typography } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Navigate } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthProvider'
import { PageHeader } from '../components/PageHeader'
import { ErrorState, LoadingState } from '../components/States'

interface Release { id: string; version: string; title: string; status: string; commit_sha: string; notes: string; failure_reason: string | null; approved: boolean }
interface Overview {
  environment: string
  affects_production: boolean
  status: string
  deployed_version: string | null
  deployed_sha: string | null
  github: { connected: boolean; repository: string; deploy_enabled: boolean; remote: { connected?: boolean; sha?: string; message?: string; reason?: string } }
  local: { available: boolean; reason?: string; branch?: string; commit_sha?: string; dirty?: boolean; ahead?: number; behind?: number; modified?: string[]; added?: string[]; deleted?: string[] }
  agent: { online: boolean; last_seen_at: string | null }
  suggested: { patch: string; minor: string; major: string }
  releases: Release[]
  domains: Array<{ host: string; checked?: boolean; reachable?: boolean; reason?: string; error?: string; status_code?: number }>
}

export function PublishingAdminPage() {
  const { user } = useAuth()
  const client = useQueryClient()
  const [kind, setKind] = useState<'patch' | 'minor' | 'major'>('patch')
  const [title, setTitle] = useState('')
  const [notes, setNotes] = useState('')
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState<Release | null>(null)
  const query = useQuery({ queryKey: ['platform-publishing'], enabled: !!user?.is_platform_admin, queryFn: async () => (await api.get<Overview>('/platform/publishing')).data })
  const refresh = () => client.invalidateQueries({ queryKey: ['platform-publishing'] })
  const create = useMutation({
    mutationFn: () => api.post<Release>('/platform/publishing/releases', {
      version: query.data?.suggested[kind] ?? '',
      title: title || query.data?.suggested[kind] || 'Release',
      notes,
      release_type: kind,
      commit_sha: query.data?.github.remote.sha || query.data?.local.commit_sha || '',
    }),
    onSuccess: async (response) => { setPending(response.data); await refresh() },
  })
  const approve = useMutation({
    mutationFn: (release: Release) => api.post(`/platform/publishing/releases/${release.id}/approve`, { password, commit_sha: release.commit_sha }),
    onSuccess: async () => refresh(),
  })
  const publish = useMutation({
    mutationFn: (release: Release) => api.post<Release>(`/platform/publishing/releases/${release.id}/publish`, { password, commit_sha: release.commit_sha }),
    onSuccess: async () => { setPending(null); setPassword(''); await refresh() },
  })
  if (!user?.is_platform_admin) return <Navigate to="/dashboard" replace />
  if (query.isLoading) return <LoadingState />
  if (query.isError || !query.data) return <ErrorState />
  const data = query.data
  const sha = data.github.remote.sha || data.local.commit_sha
  return (
    <Stack spacing={2}>
      <PageHeader title="Publishing & Releases" subtitle="A push to GitHub does not deploy. Publish Update is the only production action." action={<Button onClick={() => refresh()}>Refresh status</Button>} />
      <Alert severity={data.affects_production ? 'warning' : 'info'}>{data.affects_production ? 'Production actions on this screen change the published application.' : 'You are on localhost. Status here is the development checkout. Publish Update is refused until you use the production server.'}</Alert>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          <Chip label={data.environment.toUpperCase()} color={data.affects_production ? 'warning' : 'default'} />
          <Chip label={data.status.replaceAll('_', ' ')} />
          <Chip label={data.deployed_version ? `Published ${data.deployed_version}` : 'No published version'} />
          <Chip label={data.github.connected ? 'GitHub connected' : 'GitHub not connected'} color={data.github.connected ? 'success' : 'default'} />
          <Chip label={data.agent.online ? 'Development computer online' : 'Development computer offline'} />
        </Stack>
        <Typography sx={{ mt: 2 }}>Repository {data.github.repository}. Deploy enabled: {data.github.deploy_enabled ? 'yes' : 'no'}.</Typography>
        <Typography color="text.secondary">{data.github.remote.reason || data.github.remote.message || 'Remote main has not been read.'}</Typography>
        {data.local.available ? <Typography sx={{ mt: 1 }}>Local branch {data.local.branch} at {data.local.commit_sha?.slice(0, 12)}. Ahead {data.local.ahead ?? 0}, behind {data.local.behind ?? 0}. Changed files {(data.local.modified?.length ?? 0) + (data.local.added?.length ?? 0) + (data.local.deleted?.length ?? 0)}.</Typography> : <Typography sx={{ mt: 1 }}>{data.local.reason}</Typography>}
        {data.deployed_sha && <Typography color="text.secondary">Deployed commit {data.deployed_sha}</Typography>}
      </Paper>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Typography variant="h6">Prepare a release</Typography>
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={1} sx={{ mt: 1 }}>
          <TextField select label="Type" value={kind} onChange={(event) => setKind(event.target.value as 'patch' | 'minor' | 'major')}>{['patch', 'minor', 'major'].map((item) => <MenuItem key={item} value={item}>{item} · {data.suggested[item as 'patch']}</MenuItem>)}</TextField>
          <TextField label="Title" value={title} onChange={(event) => setTitle(event.target.value)} />
          <TextField label="Release notes" value={notes} onChange={(event) => setNotes(event.target.value)} fullWidth />
        </Stack>
        <Button sx={{ mt: 1 }} variant="contained" disabled={!sha || create.isPending} onClick={() => create.mutate()}>Prepare release {data.suggested[kind]}</Button>
        {create.isError && <Typography color="error">The release was not created. Check the commit and version.</Typography>}
      </Paper>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Typography variant="h6">Domains</Typography>
        {data.domains.map((item) => <Typography key={item.host}>{item.host}: {item.checked === false ? item.reason : item.reachable ? `reachable (${item.status_code})` : item.error || 'unreachable'}</Typography>)}
      </Paper>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Typography variant="h6">Release history</Typography>
        <Stack spacing={1} sx={{ mt: 1 }}>
          {data.releases.map((release) => (
            <Stack key={release.id} direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }}>
              <Typography sx={{ flex: 1 }}>{release.version} · {release.title} · {release.status} · {release.commit_sha.slice(0, 12)}</Typography>
              {release.failure_reason && <Typography color="error">{release.failure_reason}</Typography>}
              {release.status === 'draft' && <Button size="small" onClick={() => setPending(release)}>Review</Button>}
            </Stack>
          ))}
          {!data.releases.length && <Typography color="text.secondary">No releases have been recorded.</Typography>}
        </Stack>
      </Paper>
      <Dialog open={!!pending} onClose={() => setPending(null)} fullWidth>
        <DialogTitle>Publish {pending?.version}?</DialogTitle>
        <DialogContent>
          <Typography>Commit {pending?.commit_sha}</Typography>
          <Typography sx={{ my: 1 }}>{pending?.notes || 'No release notes.'}</Typography>
          <Typography color="text.secondary">Current published version: {data.deployed_version || 'none'}. Visibility settings are not changed. Confirming from localhost does not deploy.</Typography>
          <TextField sx={{ mt: 2 }} type="password" label="Password" value={password} onChange={(event) => setPassword(event.target.value)} fullWidth />
          {(approve.isError || publish.isError) && <Typography color="error">The release was not published.</Typography>}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setPending(null)}>Cancel</Button>
          <Button disabled={!password || !pending} onClick={() => pending && approve.mutate(pending)}>Approve commit</Button>
          <Button variant="contained" disabled={!password || !pending || !data.affects_production} onClick={() => pending && publish.mutate(pending)}>Publish Update</Button>
        </DialogActions>
      </Dialog>
    </Stack>
  )
}
