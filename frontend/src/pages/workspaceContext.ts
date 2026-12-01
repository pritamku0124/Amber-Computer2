// Shared data for the request workspace tabs (provided by RequestWorkspace via <Outlet context>).
import { useOutletContext } from 'react-router-dom'
import type { Workspace } from '../types/api'

export type WorkspaceCtx = { ws: Workspace; reload: () => Promise<void>; requestId: string }
export const useWorkspace = () => useOutletContext<WorkspaceCtx>()
