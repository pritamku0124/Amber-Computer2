import { Navigate, Route, Routes } from 'react-router-dom'
import AppLayout from './layouts/AppLayout'
import AgentLogs from './pages/AgentLogs'
import Dashboard from './pages/Dashboard'
import McpStatusPage from './pages/McpStatus'
import NewRequest from './pages/NewRequest'
import ProductDetails from './pages/ProductDetails'
import RequestWorkspace from './pages/RequestWorkspace'
import Requests from './pages/Requests'
import ReviewCenter from './pages/ReviewCenter'
import ComparisonTab from './pages/workspace/ComparisonTab'
import DiscoveryTab from './pages/workspace/DiscoveryTab'
import RecommendationTab from './pages/workspace/RecommendationTab'
import VerificationTab from './pages/workspace/VerificationTab'

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<Dashboard />} />
        <Route path="new" element={<NewRequest />} />
        <Route path="requests" element={<Requests />} />
        <Route path="requests/:id" element={<RequestWorkspace />}>
          <Route index element={<Navigate to="recommendation" replace />} />
          <Route path="discovery" element={<DiscoveryTab />} />
          <Route path="verification" element={<VerificationTab />} />
          <Route path="comparison" element={<ComparisonTab />} />
          <Route path="recommendation" element={<RecommendationTab />} />
        </Route>
        <Route path="products/:id" element={<ProductDetails />} />
        <Route path="reviews" element={<ReviewCenter />} />
        <Route path="logs" element={<AgentLogs />} />
        <Route path="mcp" element={<McpStatusPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
