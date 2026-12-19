import axios from 'axios';

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api';

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 60000,
});

export function extractApiError(error, fallback = 'Request failed') {
  if (!error) return fallback;
  if (error.response) {
    const data = error.response.data;
    if (typeof data?.detail === 'string') {
      return data.detail;
    }
    if (Array.isArray(data?.detail)) {
      return data.detail
        .map((item) => {
          const loc = Array.isArray(item.loc) ? item.loc.join('.') : '';
          return loc ? `${loc}: ${item.msg}` : item.msg;
        })
        .join('; ');
    }
    return `HTTP ${error.response.status}: ${error.response.statusText || fallback}`;
  }
  if (error.request) {
    return `Network error: unable to reach API at ${API_BASE_URL}`;
  }
  return error.message || fallback;
}

export const healthApi = {
  getHealth: (live = false) =>
    apiClient.get('/health', { params: { live } }).then((r) => r.data),
};

export const documentsApi = {
  listDocuments: () => apiClient.get('/documents').then((r) => r.data),
  uploadDocument: (formData) =>
    apiClient
      .post('/documents/upload', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      .then((r) => r.data),
};

export const regulationsApi = {
  listFrameworks: () => apiClient.get('/frameworks').then((r) => r.data),
  createFramework: (payload) =>
    apiClient.post('/frameworks', payload).then((r) => r.data),
  getFramework: (frameworkId) =>
    apiClient.get(`/frameworks/${frameworkId}`).then((r) => r.data),
  listRequirements: (frameworkId) =>
    apiClient.get(`/frameworks/${frameworkId}/requirements`).then((r) => r.data),
  createRequirement: (frameworkId, payload) =>
    apiClient
      .post(`/frameworks/${frameworkId}/requirements`, payload)
      .then((r) => r.data),
};

export const controlsApi = {
  listControls: () => apiClient.get('/controls').then((r) => r.data),
  createControl: (payload) =>
    apiClient.post('/controls', payload).then((r) => r.data),
  getControl: (controlId) =>
    apiClient.get(`/controls/${controlId}`).then((r) => r.data),
  listControlTests: (controlId) =>
    apiClient.get(`/controls/${controlId}/tests`).then((r) => r.data),
  createControlTest: (controlId, payload) =>
    apiClient.post(`/controls/${controlId}/tests`, payload).then((r) => r.data),
};

export const auditsApi = {
  listAuditReports: () => apiClient.get('/audit-reports').then((r) => r.data),
  createAuditReport: (payload) =>
    apiClient.post('/audit-reports', payload).then((r) => r.data),
  getAuditReport: (reportId) =>
    apiClient.get(`/audit-reports/${reportId}`).then((r) => r.data),
  extractFindings: (reportId) =>
    apiClient
      .post(`/audit-reports/${reportId}/extract-findings`)
      .then((r) => r.data),
  createFinding: (reportId, payload) =>
    apiClient
      .post(`/audit-reports/${reportId}/findings`, payload)
      .then((r) => r.data),
  listReviewQueue: () =>
    apiClient.get('/audit-findings/review-queue').then((r) => r.data),
  decideFinding: (findingId, payload) =>
    apiClient
      .post(`/review/findings/${findingId}/decision`, payload)
      .then((r) => r.data),
};

export const remediationsApi = {
  listRemediations: (params = {}) =>
    apiClient.get('/remediations', { params }).then((r) => r.data),
  createRemediation: (payload) =>
    apiClient.post('/remediations', payload).then((r) => r.data),
  getRemediation: (taskId) =>
    apiClient.get(`/remediations/${taskId}`).then((r) => r.data),
  updateRemediation: (taskId, payload) =>
    apiClient.patch(`/remediations/${taskId}`, payload).then((r) => r.data),
  completeRemediation: (taskId, payload) =>
    apiClient
      .post(`/remediations/${taskId}/complete`, payload)
      .then((r) => r.data),
};

export const policiesApi = {
  listPolicies: () => apiClient.get('/policies').then((r) => r.data),
  createPolicy: (payload) =>
    apiClient.post('/policies', payload).then((r) => r.data),
  getPolicy: (policyId) =>
    apiClient.get(`/policies/${policyId}`).then((r) => r.data),
  listPolicyVersions: (policyId) =>
    apiClient.get(`/policies/${policyId}/versions`).then((r) => r.data),
  createPolicyVersion: (policyId, payload) =>
    apiClient
      .post(`/policies/${policyId}/versions`, payload)
      .then((r) => r.data),
  comparePolicyVersions: (policyId, params = {}) =>
    apiClient
      .get(`/policies/${policyId}/compare`, { params })
      .then((r) => r.data),
  approvePolicyVersion: (policyId, versionId, payload) =>
    apiClient
      .post(`/policies/${policyId}/versions/${versionId}/approve`, payload)
      .then((r) => r.data),
};

export const gapsApi = {
  scanGaps: (payload = { enrich_with_hindsight: true }) =>
    apiClient.post('/gaps/scan', payload).then((r) => r.data),
  listGaps: (params = {}) =>
    apiClient.get('/gaps', { params }).then((r) => r.data),
  getGap: (gapId) => apiClient.get(`/gaps/${gapId}`).then((r) => r.data),
  updateGapStatus: (gapId, payload) =>
    apiClient.patch(`/gaps/${gapId}/status`, payload).then((r) => r.data),
};

export const chatApi = {
  askComplianceChat: (payload) =>
    apiClient.post('/chat/compliance', payload).then((r) => r.data),
};

export const memoryApi = {
  listMemoryLogs: (params = {}) =>
    apiClient.get('/memory/logs', { params }).then((r) => r.data),
  retryPending: (params = { limit: 50, include_future_backoff: true }) =>
    apiClient.post('/memory/retry-pending', null, { params }).then((r) => r.data),
};
