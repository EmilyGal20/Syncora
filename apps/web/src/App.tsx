import { lazy, Suspense } from 'react'
import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from './api/client'
import { useAuth } from './auth/AuthProvider'
import { InstallHelpHost } from './components/InstallAppButton'
import { LoadingState } from './components/States'
import { AppShell } from './layout/AppShell'

const AdminPage=lazy(()=>import('./pages/AdminPage').then(m=>({default:m.AdminPage})))
const DashboardPage=lazy(()=>import('./pages/DashboardPage').then(m=>({default:m.DashboardPage})))
const LoginPage=lazy(()=>import('./pages/LoginPage').then(m=>({default:m.LoginPage})))
const RegistrationPage=lazy(()=>import('./pages/RegistrationPage').then(m=>({default:m.RegistrationPage})))
const SupportPage=lazy(()=>import('./pages/SupportPage').then(m=>({default:m.SupportPage})))
const TasksPage=lazy(()=>import('./pages/TasksPage').then(m=>({default:m.TasksPage})))
const CalendarPage=lazy(()=>import('./pages/CalendarPage').then(m=>({default:m.CalendarPage})))
const TeamsPage=lazy(()=>import('./pages/TeamsPage').then(m=>({default:m.TeamsPage})))
const AnnouncementsPage=lazy(()=>import('./pages/AnnouncementsPage').then(m=>({default:m.AnnouncementsPage})))
const SettingsPage=lazy(()=>import('./pages/SettingsPage').then(m=>({default:m.SettingsPage})))
const PlatformPage=lazy(()=>import('./pages/PlatformPage').then(m=>({default:m.PlatformPage})))
const FilesPage=lazy(()=>import('./pages/FilesPage').then(m=>({default:m.FilesPage})))
const BandModulePage=lazy(()=>import('./pages/BandModulePage').then(m=>({default:m.BandModulePage})))
const NotesPage=lazy(()=>import('./pages/NotesPage').then(m=>({default:m.NotesPage})))
const ChangePasswordPage=lazy(()=>import('./pages/ChangePasswordPage').then(m=>({default:m.ChangePasswordPage})))
const TaskFlowHost=lazy(()=>import('./pages/TaskFlowHost').then(m=>({default:m.TaskFlowHost})))
const PublicBookingPage=lazy(()=>import('./pages/PublicBookingPage').then(m=>({default:m.PublicBookingPage})))
const GuestBookingStatusPage=lazy(()=>import('./pages/GuestBookingStatusPage').then(m=>({default:m.GuestBookingStatusPage})))
const InstallPage=lazy(()=>import('./pages/InstallPage').then(m=>({default:m.InstallPage})))
const WebsiteAdminPage=lazy(()=>import('./pages/WebsiteAdminPage').then(m=>({default:m.WebsiteAdminPage})))
const PublishingAdminPage=lazy(()=>import('./pages/PublishingAdminPage').then(m=>({default:m.PublishingAdminPage})))
const PrivateAccessPage=lazy(()=>import('./pages/PrivateAccessPage').then(m=>({default:m.PrivateAccessPage})))

function AccessBoundary(){const location=useLocation();const gate=useQuery({queryKey:['access-gate'],queryFn:async()=>(await api.get('/access/gate')).data,staleTime:5000});if(gate.isLoading)return <LoadingState/>;const data=gate.data as {visibility?:string;admitted?:boolean;maintenance?:boolean;administrator?:boolean}|undefined;const status=(gate.error as {response?:{status?:number}}|null)?.response?.status;if(status===403)return <PrivateAccessPage mode="local"/>;if(!data||gate.isError||data.administrator)return <Outlet/>;if(data.maintenance&&location.pathname!=='/maintenance'&&location.pathname!=='/access')return <Navigate to="/maintenance" replace/>;if(data.visibility==='private'&&!data.admitted&&location.pathname!=='/access'&&location.pathname!=='/private')return <Navigate to="/private" replace/>;return <Outlet/>}

function Protected(){const {user,loading}=useAuth();if(loading)return <LoadingState/>;return user?<Outlet/>:<Navigate to="/login" replace/>}
function WorkspaceAccess(){const {user}=useAuth();return user?.must_change_password?<Navigate to="/change-password" replace/>:<Outlet/>}
export default function App(){return <Suspense fallback={<LoadingState/>}><InstallHelpHost/><Routes><Route path="/" element={<Navigate to="/login" replace/>}/><Route path="/landing-guide" element={<Navigate to="/login" replace/>}/><Route path="/install" element={<InstallPage/>}/><Route element={<AccessBoundary/>}><Route path="/login" element={<LoginPage/>}/><Route path="/register" element={<RegistrationPage/>}/><Route path="/contact" element={<SupportPage/>}/><Route path="/book/status/:token" element={<GuestBookingStatusPage/>}/><Route path="/book/:slug" element={<PublicBookingPage/>}/><Route element={<Protected/>}><Route path="/change-password" element={<ChangePasswordPage/>}/><Route element={<WorkspaceAccess/>}><Route element={<AppShell/>}><Route path="dashboard" element={<DashboardPage/>}/><Route path="tasks" element={<TasksPage/>}/><Route path="flow" element={<Navigate to="/flow/dashboard" replace/>}/><Route path="flow/*" element={<TaskFlowHost/>}/><Route path="schedule" element={<CalendarPage/>}/><Route path="notes" element={<NotesPage/>}/><Route path="teams" element={<TeamsPage/>}/><Route path="announcements" element={<AnnouncementsPage/>}/><Route path="files" element={<FilesPage/>}/><Route path="band/:module" element={<BandModulePage/>}/><Route path="admin" element={<AdminPage/>}/><Route path="platform" element={<PlatformPage/>}/><Route path="platform/website" element={<WebsiteAdminPage/>}/><Route path="platform/publishing" element={<PublishingAdminPage/>}/><Route path="settings" element={<SettingsPage/>}/><Route path="support" element={<SupportPage/>}/></Route></Route></Route><Route path="/access" element={<PrivateAccessPage/>}/><Route path="/private" element={<PrivateAccessPage/>}/><Route path="/maintenance" element={<PrivateAccessPage mode="maintenance"/>}/></Route><Route path="*" element={<Navigate to="/" replace/>}/></Routes></Suspense>}
