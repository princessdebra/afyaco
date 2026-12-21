// Thin client for the Afyaco backend (backend/app — FastAPI).
// Defaults to '' (same-origin, relative paths) so requests go through Vite's
// dev proxy (see vite.config.js: '/api' -> localhost:8200) — this works
// whether the page is opened as localhost:5173 or through an ngrok/tunnel
// hostname on a phone, with no CORS involved either way. Set
// VITE_API_BASE_URL only to point at a backend NOT reachable from the
// machine running `vite` itself (e.g. a fully separate deployed API).
const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '';

const TOKEN_KEY = 'afyaco.token';
const TENANT_KEY = 'afyaco.tenant';
const TENANT_NAME_KEY = 'afyaco.tenantName';
const ROLE_KEY = 'afyaco.role';
const NAME_KEY = 'afyaco.name';

export const session = {
  get token() {
    return localStorage.getItem(TOKEN_KEY);
  },
  get tenantSlug() {
    return localStorage.getItem(TENANT_KEY);
  },
  // The insurer/organisation's display name, as the backend named it at
  // login — never hardcode an insurer name in a page, use this instead.
  get tenantName() {
    return localStorage.getItem(TENANT_NAME_KEY);
  },
  get role() {
    return localStorage.getItem(ROLE_KEY);
  },
  get fullName() {
    return localStorage.getItem(NAME_KEY);
  },
  isAuthenticated() {
    return Boolean(localStorage.getItem(TOKEN_KEY));
  },
  set({ token, tenantSlug, tenantName, role, fullName }) {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(TENANT_KEY, tenantSlug);
    if (tenantName) localStorage.setItem(TENANT_NAME_KEY, tenantName);
    localStorage.setItem(ROLE_KEY, role);
    if (fullName) localStorage.setItem(NAME_KEY, fullName);
    resetMemberCache();
  },
  clear() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(TENANT_KEY);
    localStorage.removeItem(TENANT_NAME_KEY);
    localStorage.removeItem(ROLE_KEY);
    localStorage.removeItem(NAME_KEY);
    resetMemberCache();
  },
};

class ApiError extends Error {
  constructor(message, status, body) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

async function request(path, { method = 'GET', body, auth = true } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (auth && session.token) headers.Authorization = `Bearer ${session.token}`;

  let res;
  try {
    res = await fetch(`${BASE_URL}${path}`, {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch (err) {
    throw new ApiError(
      `Could not reach the backend at ${BASE_URL}. Is the SSH tunnel to the devserver open?`,
      0,
      null
    );
  }

  if (res.status === 401) {
    session.clear();
  }

  if (!res.ok) {
    const payload = await res.json().catch(() => null);
    const detail = payload?.detail;
    const message = detail ? (typeof detail === 'string' ? detail : JSON.stringify(detail)) : `Request failed (${res.status})`;
    throw new ApiError(message, res.status, payload);
  }

  if (res.status === 204) return null;
  return res.json();
}

export const api = {
  login: (email, password) =>
    request('/api/v1/auth/login', {
      method: 'POST',
      auth: false,
      body: { email, password },
    }),

  getMyMember: () => request('/api/v1/members/me'),
  getMember: (externalRef) => request(`/api/v1/members/${externalRef}`),
  getMemberById: (id) => request(`/api/v1/members/by-id/${id}`),
  getMemberBenefits: (externalRef) => request(`/api/v1/members/${externalRef}/benefits`),
  getDependants: (externalRef) => request(`/api/v1/members/${externalRef}/dependants`),

  listProviders: (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return request(`/api/v1/providers${qs ? `?${qs}` : ''}`);
  },

  listRecommendations: (memberId, kind) =>
    request(`/api/v1/recommendations?member_id=${memberId}${kind ? `&kind=${kind}` : ''}`),

  listAppointments: (memberId) =>
    request(`/api/v1/appointments${memberId ? `?member_id=${memberId}` : ''}`),
  getAppointment: (id) => request(`/api/v1/appointments/${id}`),
  createAppointment: (payload) => request('/api/v1/appointments', { method: 'POST', body: payload }),
  cancelAppointment: (id) => request(`/api/v1/appointments/${id}/cancel`, { method: 'POST' }),
  rescheduleAppointment: (id, scheduledAt) =>
    request(`/api/v1/appointments/${id}/reschedule`, { method: 'POST', body: { scheduled_at: scheduledAt } }),

  startConsultation: (appointmentId) =>
    request('/api/v1/consultations/start', { method: 'POST', body: { appointment_id: appointmentId } }),
  endConsultation: (id) => request(`/api/v1/consultations/${id}/end`, { method: 'POST' }),

  listClaims: (memberId) => request(`/api/v1/claims${memberId ? `?member_id=${memberId}` : ''}`),
  getClaim: (id) => request(`/api/v1/claims/${id}`),
  createClaim: (payload) => request('/api/v1/claims', { method: 'POST', body: payload }),

  createPreauth: (payload) => request('/api/v1/preauth', { method: 'POST', body: payload }),
  getPreauth: (id) => request(`/api/v1/preauth/${id}`),

  createLabOrder: (payload) => request('/api/v1/recommendations/lab-order', { method: 'POST', body: payload }),
  refillPrescription: (recommendationId) =>
    request(`/api/v1/recommendations/${recommendationId}/refill`, { method: 'POST' }),

  getEligibleDoctors: () => request('/api/v1/providers/eligible'),
  getMyProvider: () => request('/api/v1/providers/me'),
  setMyStatus: (status) => request('/api/v1/providers/me/status', { method: 'PATCH', body: { status } }),
  createPrescription: (payload) => request('/api/v1/recommendations/prescription', { method: 'POST', body: payload }),
  createLabOrderClinician: (payload) =>
    request('/api/v1/recommendations/lab-order/clinician', { method: 'POST', body: payload }),
  fulfilRecommendation: (recommendationId, payload) =>
    request(`/api/v1/recommendations/${recommendationId}/fulfil`, { method: 'POST', body: payload }),

  getOrder: (orderId) => request(`/api/v1/fulfilment-orders/${orderId}`),
  getMyOrders: () => request('/api/v1/fulfilment-orders/mine'),
  getOrderMessages: (orderId) => request(`/api/v1/fulfilment-orders/${orderId}/messages`),

  getClinicalContext: (memberId) => request(`/api/v1/members/${memberId}/clinical-context`),
  listMyAllergies: () => request('/api/v1/members/me/allergies'),
  addMyAllergy: (payload) => request('/api/v1/members/me/allergies', { method: 'POST', body: payload }),
  listMyConditions: () => request('/api/v1/members/me/conditions'),
  addMyCondition: (payload) => request('/api/v1/members/me/conditions', { method: 'POST', body: payload }),

  searchIcd11: (search) => request(`/api/v1/icd11?search=${encodeURIComponent(search || '')}`),
  createDiagnosis: (payload) => request('/api/v1/diagnoses', { method: 'POST', body: payload }),
  listDiagnoses: (memberId) => request(`/api/v1/diagnoses?member_id=${memberId}`),

  createUpload: (payload) => request('/api/v1/uploads', { method: 'POST', body: payload }),
  createExternalPrescription: (payload) => request('/api/v1/recommendations/external-prescription', { method: 'POST', body: payload }),

  listPendingAppointments: () => request('/api/v1/appointments/pending'),
  listMyProviderAppointments: () => request('/api/v1/appointments/mine'),
  listMyPatientsClaims: () => request('/api/v1/claims/mine'),
  confirmAppointment: (id) => request(`/api/v1/appointments/${id}/confirm`, { method: 'POST' }),
  declineAppointment: (id) => request(`/api/v1/appointments/${id}/decline`, { method: 'POST' }),

  getChatMessages: (consultationId) => request(`/api/v1/chat/${consultationId}/messages`),

  listMyConversations: () => request('/api/v1/consultations/mine'),
  getConsultationByAppointment: (appointmentId) => request(`/api/v1/consultations/by-appointment/${appointmentId}`),

  scanFood: (imageDataUrl, note) =>
    request('/api/v1/health-ai/food-scan', { method: 'POST', body: { image_data_url: imageDataUrl, note: note || null } }),
  getFitnessPlan: (payload) => request('/api/v1/health-ai/fitness-plan', { method: 'POST', body: payload }),
  getRecipeIdeas: (imageDataUrl, note, ingredients) =>
    request('/api/v1/health-ai/recipe-ideas', {
      method: 'POST',
      body: { image_data_url: imageDataUrl, note: note || null, ingredients: ingredients || null },
    }),
  correctMeal: (id, items) => request(`/api/v1/health-ai/entries/${id}`, { method: 'PATCH', body: { items } }),
  saveWorkoutSession: (payload) => request('/api/v1/health-ai/workout-session', { method: 'POST', body: payload }),
  getFitnessProfile: () => request('/api/v1/health-ai/profile'),
  saveFitnessProfile: (payload) => request('/api/v1/health-ai/profile', { method: 'PUT', body: payload }),
  addBodyMetrics: (payload) => request('/api/v1/health-ai/metrics', { method: 'POST', body: payload }),
  getEntryPhoto: (id) => request(`/api/v1/health-ai/entries/${id}/photo`),
  getProgressReport: (period) => request('/api/v1/health-ai/progress-report', { method: 'POST', body: { period } }),
  listHealthEntries: (kind) => request(`/api/v1/health-ai/entries?kind=${kind}`),
  deleteHealthEntry: (id) => request(`/api/v1/health-ai/entries/${id}`, { method: 'DELETE' }),

  getWellnessConsent: () => request('/api/v1/wellness/consent'),
  giveWellnessConsent: () => request('/api/v1/wellness/consent', { method: 'POST', body: { accepted: true } }),
  listWellnessConversations: () => request('/api/v1/wellness/conversations'),
  // kind: general (the member's own questions) | activity (check-ins on things
  // they tried) | reflection (the weekly one). Reuses the open thread of that
  // kind rather than starting a new one each time.
  createWellnessConversation: (kind = 'general') =>
    request(`/api/v1/wellness/conversations?kind=${encodeURIComponent(kind)}`, { method: 'POST' }),
  getWellnessMessages: (conversationId) => request(`/api/v1/wellness/conversations/${conversationId}/messages`),
  getCrisisFlag: (conversationId) => request(`/api/v1/wellness/crisis-flags/${conversationId}`),
  acknowledgeCrisisFlag: (conversationId) =>
    request(`/api/v1/wellness/crisis-flags/${conversationId}/acknowledge`, { method: 'POST' }),
  getWellbeingProfile: () => request('/api/v1/wellness/profile'),
  giveProfilingConsent: () => request('/api/v1/wellness/profile/consent', { method: 'POST' }),
  withdrawProfilingConsent: (erase = false) =>
    request(`/api/v1/wellness/profile/consent?erase=${erase ? 'true' : 'false'}`, { method: 'DELETE' }),
  setWellbeingGoals: (areas) => request('/api/v1/wellness/goals', { method: 'POST', body: { areas } }),
  postWellbeingCheckin: (c) => request('/api/v1/wellness/checkins', { method: 'POST', body: c }),
  setWellbeingReminders: (enabled, hour) => request('/api/v1/wellness/reminders', { method: 'PUT', body: { enabled, hour } }),
  getJourneyCatalogue: () => request('/api/v1/wellness/journeys/catalogue'),
  startJourney: (code) => request('/api/v1/wellness/journeys', { method: 'POST', body: { code } }),
  stopJourney: (id) => request(`/api/v1/wellness/journeys/${id}`, { method: 'DELETE' }),
  getWellbeingRewards: () => request('/api/v1/wellness/rewards'),
  listChallenges: () => request('/api/v1/wellness/challenges'),
  joinChallenge: (code) => request('/api/v1/wellness/challenges', { method: 'POST', body: { code } }),
  logChallengeDay: (id) => request(`/api/v1/wellness/challenges/${id}/log`, { method: 'POST' }),
  leaveChallenge: (id) => request(`/api/v1/wellness/challenges/${id}`, { method: 'DELETE' }),
  pauseChallenge: (id) => request(`/api/v1/wellness/challenges/${id}/pause`, { method: 'POST' }),
  resumeChallenge: (id) => request(`/api/v1/wellness/challenges/${id}/resume`, { method: 'POST' }),
  deleteChatHistory: () => request('/api/v1/wellness/conversations', { method: 'DELETE' }),
  setLegalHold: (conversationId, hold, reason) =>
    request(`/api/v1/wellness/crisis-flags/${conversationId}/hold`, { method: 'POST', body: { hold, reason } }),
  getContentMeta: () => request('/api/v1/wellness/content/meta'),
  getContentSummary: () => request('/api/v1/wellness/content/summary'),
  listContentItems: ({ state = 'all', item_type } = {}) =>
    request(`/api/v1/wellness/content/items?state=${state}${item_type ? `&item_type=${item_type}` : ''}`),
  reviewContentItem: (itemType, id, body) =>
    request(`/api/v1/wellness/content/items/${itemType}/${id}/review`, { method: 'POST', body }),
  listContentReviewers: () => request('/api/v1/wellness/content/reviewers'),
  setContentReviewerAreas: (userId, areas) =>
    request(`/api/v1/wellness/content/reviewers/${userId}`, { method: 'PATCH', body: { areas } }),
  getWellbeingProgress: () => request('/api/v1/wellness/progress'),
  getRecommendedMicrosteps: () => request('/api/v1/wellness/microsteps/recommended'),
  tryMicrostep: (id) => request(`/api/v1/wellness/microsteps/${id}/try`, { method: 'POST' }),
  // The Live Form Coach's own agent. Send [] for the opening greeting; it
  // returns {reply, options, action, plans} where action, if present, has
  // already been checked against the member's own saved plans server-side.
  // `session` is sent only while a set is actually running; it switches the
  // agent into mid-workout mode and unlocks skip/end actions.
  coachChat: (messages, session = null) =>
    request('/api/v1/health-ai/coach-chat', { method: 'POST', body: { messages, session } }),
  reflectOnMicrostep: (recordId, rating) =>
    request(`/api/v1/wellness/microsteps/interventions/${recordId}/reflect`, { method: 'POST', body: { rating } }),
  setIntention: (interventionId, frequency, preferredTime) =>
    request(`/api/v1/wellness/microsteps/${interventionId}/intention`, { method: 'POST', body: { frequency, preferred_time: preferredTime } }),
  listIntentions: () => request('/api/v1/wellness/intentions'),
  deleteIntention: (id) => request(`/api/v1/wellness/intentions/${id}`, { method: 'DELETE' }),
  getCurrentReflection: () => request('/api/v1/wellness/reflections/current'),
  submitWeeklyReflection: (body) => request('/api/v1/wellness/reflections', { method: 'POST', body }),
  requestHumanSupport: (payload) => request('/api/v1/wellness/human-support', { method: 'POST', body: payload }),
  listSupportRequests: () => request('/api/v1/wellness/support-requests'),
  acceptSupportRequest: (id) => request(`/api/v1/wellness/support-requests/${id}/accept`, { method: 'POST' }),
  resolveSupportRequest: (id) => request(`/api/v1/wellness/support-requests/${id}/resolve`, { method: 'POST' }),

  listNotifications: () => request('/api/v1/notifications'),
  getUnreadCount: () => request('/api/v1/notifications/unread-count'),
  markNotificationRead: (id) => request(`/api/v1/notifications/${id}/read`, { method: 'POST' }),
  markAllNotificationsRead: () => request('/api/v1/notifications/read-all', { method: 'POST' }),

  // The upload endpoint needs the auth header (it checks ownership before
  // streaming bytes back), so a plain <img src="..."> can't fetch it — this
  // fetches it manually and hands back an object URL to assign instead.
  async getUploadBlobUrl(uploadId) {
    const res = await fetch(`${BASE_URL}/api/v1/uploads/${uploadId}`, {
      headers: session.token ? { Authorization: `Bearer ${session.token}` } : {},
    });
    if (!res.ok) throw new ApiError('Could not load this file.', res.status, null);
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  },
};

function wsBaseUrl() {
  const base = BASE_URL || window.location.origin;
  return base.replace(/^http/, 'ws');
}

// WebSocket URL for a chat room — converts the same BASE_URL/relative-proxy
// logic the REST client uses into a ws(s):// URL, since fetch() and
// WebSocket don't share a base.
export function chatWsUrl(consultationId) {
  return `${wsBaseUrl()}/api/v1/chat/${consultationId}/ws?token=${encodeURIComponent(session.token || '')}`;
}

// Same shape, different room namespace — a member asking a pharmacy/lab
// about an order's progress, not a clinician consultation.
export function orderChatWsUrl(orderId) {
  return `${wsBaseUrl()}/api/v1/fulfilment-orders/${orderId}/ws?token=${encodeURIComponent(session.token || '')}`;
}

// One socket per session — every message/appointment-reminder notification
// for the logged-in user arrives here, regardless of which page they're on.
export function notificationsWsUrl() {
  return `${wsBaseUrl()}/api/v1/notifications/ws?token=${encodeURIComponent(session.token || '')}`;
}

// WebRTC signaling relay for a given consultation's video call — carries SDP/
// ICE messages only, never media (that's peer-to-peer once connected).
export function callSignalWsUrl(consultationId) {
  return `${wsBaseUrl()}/api/v1/call/${consultationId}/signal?token=${encodeURIComponent(session.token || '')}`;
}

// Wellness chatbot conversation room.
export function wellnessChatWsUrl(conversationId) {
  return `${wsBaseUrl()}/api/v1/wellness/conversations/${conversationId}/ws?token=${encodeURIComponent(session.token || '')}`;
}

// Cached lookup of the logged-in user's own member record — resolved via
// /members/me (backed by User.member_id), not a hardcoded demo member, so
// this works for whichever tenant/member is actually signed in.
let memberPromise = null;
export function getCurrentMember() {
  if (!memberPromise) {
    memberPromise = api.getMyMember();
  }
  return memberPromise;
}
export function getCurrentMemberId() {
  return getCurrentMember().then((m) => m.id);
}
export function resetMemberCache() {
  memberPromise = null;
}

export { ApiError, BASE_URL };
