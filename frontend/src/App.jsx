import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import Layout from './components/Layout';
import { ThemeProvider } from './context/ThemeContext';
import { ToastProvider } from './context/ToastContext';
import ChatPage from './pages/ChatPage';
import ControlsPage from './pages/ControlsPage';
import DashboardPage from './pages/DashboardPage';
import DocumentsPage from './pages/DocumentsPage';
import FindingsPage from './pages/FindingsPage';
import GapsPage from './pages/GapsPage';
import PoliciesPage from './pages/PoliciesPage';
import RegulationsPage from './pages/RegulationsPage';
import RemediationsPage from './pages/RemediationsPage';

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={<Layout />}>
              <Route index element={<DashboardPage />} />
              <Route path="documents" element={<DocumentsPage />} />
              <Route path="regulations" element={<RegulationsPage />} />
              <Route path="controls" element={<ControlsPage />} />
              <Route path="findings" element={<FindingsPage />} />
              <Route path="remediations" element={<RemediationsPage />} />
              <Route path="policies" element={<PoliciesPage />} />
              <Route path="gaps" element={<GapsPage />} />
              <Route path="chat" element={<ChatPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </ThemeProvider>
  );
}
