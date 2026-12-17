import type {
  ApiErrorPayload,
  OpsCaseDetailResponse,
  OpsCaseListParams,
  OpsCaseListResponse,
  OpsConversationDetailParams,
  OpsConversationDetailResponse,
  OpsConversationListParams,
  OpsConversationListResponse,
  OpsDashboardResponse,
  OpsEventListParams,
  OpsEventListResponse,
  OpsGlobalEventListParams,
  OpsGlobalEventListResponse,
  OpsProcessingListParams,
  OpsProcessingListResponse,
} from './opsTypes';

export type OpsApiErrorKind =
  | 'unauthorized'
  | 'not_configured'
  | 'unavailable'
  | 'validation'
  | 'not_found'
  | 'network'
  | 'malformed'
  | 'http';

export class OpsApiError extends Error {
  public readonly kind: OpsApiErrorKind;
  public readonly status: number | null;
  public readonly code: string;

  constructor(
    kind: OpsApiErrorKind,
    status: number | null,
    code: string,
    message: string,
  ) {
    super(message);
    this.name = 'OpsApiError';
    this.kind = kind;
    this.status = status;
    this.code = code;
  }
}

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000';

export function getApiBaseUrl(overrideBaseUrl?: string): string {
  const configured =
    overrideBaseUrl ??
    (import.meta.env.VITE_API_BASE_URL as string | undefined) ??
    '';
  const cleaned = configured.trim().replace(/\/+$/, '');
  return cleaned || DEFAULT_API_BASE_URL;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function hasNumberField(obj: Record<string, unknown>, key: string): boolean {
  return typeof obj[key] === 'number' && Number.isFinite(obj[key]);
}

function hasNumberMap(obj: Record<string, unknown>, key: string): boolean {
  const mapVal = obj[key];
  if (!isPlainObject(mapVal)) {
    return false;
  }
  return Object.values(mapVal).every(
    (entry) => typeof entry === 'number' && Number.isFinite(entry),
  );
}

function hasStringMap(obj: Record<string, unknown>, key: string): boolean {
  const mapVal = obj[key];
  if (!isPlainObject(mapVal)) {
    return false;
  }
  return Object.values(mapVal).every((entry) => typeof entry === 'string');
}

function isDashboardResponse(data: unknown): data is OpsDashboardResponse {
  if (!isPlainObject(data)) {
    return false;
  }
  return (
    typeof data.simulation_notice === 'string' &&
    hasNumberField(data, 'total_conversations') &&
    hasNumberField(data, 'nonterminal_conversations') &&
    hasNumberMap(data, 'conversations_by_state') &&
    hasNumberField(data, 'total_cases') &&
    hasNumberMap(data, 'cases_by_status') &&
    hasNumberField(data, 'total_transaction_searches') &&
    hasNumberMap(data, 'confirmations_by_status') &&
    hasNumberField(data, 'pending_confirmations') &&
    hasNumberField(data, 'total_agent_events') &&
    hasNumberField(data, 'total_processing_attempts') &&
    hasNumberField(data, 'failed_processing_attempts') &&
    hasNumberField(data, 'active_processing_records') &&
    hasNumberField(data, 'unresolved_failed_processing_records') &&
    hasNumberField(data, 'failed_understanding_attempts') &&
    hasNumberField(data, 'validation_failures') &&
    hasNumberField(data, 'unique_conversations_with_failures') &&
    hasNumberMap(data, 'processing_records_by_status') &&
    hasStringMap(data, 'metric_definitions')
  );
}

function isPaginatedResponse(data: unknown): boolean {
  if (!isPlainObject(data)) {
    return false;
  }
  return (
    Array.isArray(data.items) &&
    hasNumberField(data, 'total') &&
    hasNumberField(data, 'limit') &&
    hasNumberField(data, 'offset') &&
    typeof data.has_more === 'boolean'
  );
}

function isCaseSummary(item: unknown): boolean {
  if (!isPlainObject(item)) {
    return false;
  }
  return (
    typeof item.case_reference === 'string' &&
    typeof item.status === 'string' &&
    typeof item.is_simulated === 'boolean' &&
    typeof item.issue_category === 'string' &&
    hasNumberField(item, 'conversation_id') &&
    typeof item.session_reference === 'string' &&
    typeof item.created_at === 'string'
  );
}

function isOpsEventItem(item: unknown): boolean {
  if (!isPlainObject(item)) {
    return false;
  }
  return (
    hasNumberField(item, 'event_id') &&
    hasNumberField(item, 'conversation_id') &&
    typeof item.session_reference === 'string' &&
    typeof item.event_type === 'string' &&
    typeof item.event_status === 'string' &&
    typeof item.created_at === 'string'
  );
}

function isCaseDetailResponse(data: unknown): data is OpsCaseDetailResponse {
  if (!isPlainObject(data)) {
    return false;
  }
  return (
    typeof data.case_reference === 'string' &&
    typeof data.status === 'string' &&
    typeof data.is_simulated === 'boolean' &&
    typeof data.simulation_notice === 'string' &&
    typeof data.created_at === 'string' &&
    hasNumberField(data, 'conversation_id') &&
    typeof data.session_reference === 'string' &&
    typeof data.issue_category === 'string' &&
    typeof data.explanation === 'string' &&
    Array.isArray(data.lifecycle_events) &&
    data.lifecycle_events.every(isOpsEventItem)
  );
}

function isConversationSummary(item: unknown): boolean {
  if (!isPlainObject(item)) {
    return false;
  }
  return (
    hasNumberField(item, 'conversation_id') &&
    typeof item.session_reference === 'string' &&
    typeof item.current_state === 'string' &&
    typeof item.status === 'string' &&
    typeof item.is_terminal === 'boolean' &&
    typeof item.created_at === 'string' &&
    typeof item.updated_at === 'string' &&
    hasNumberField(item, 'message_count') &&
    hasNumberField(item, 'event_count') &&
    typeof item.has_case === 'boolean'
  );
}

function isOpsMessageItem(item: unknown): boolean {
  if (!isPlainObject(item)) {
    return false;
  }
  return (
    hasNumberField(item, 'message_id') &&
    typeof item.role === 'string' &&
    typeof item.content === 'string' &&
    typeof item.created_at === 'string'
  );
}

function isProcessingRecordItem(item: unknown): boolean {
  if (!isPlainObject(item)) {
    return false;
  }
  return (
    hasNumberField(item, 'process_id') &&
    hasNumberField(item, 'conversation_id') &&
    typeof item.session_reference === 'string' &&
    hasNumberField(item, 'message_id') &&
    typeof item.message_reference === 'string' &&
    typeof item.status === 'string' &&
    hasNumberField(item, 'attempt_count') &&
    typeof item.created_at === 'string'
  );
}

function isConversationDetailResponse(
  data: unknown,
): data is OpsConversationDetailResponse {
  if (!isPlainObject(data)) {
    return false;
  }
  return (
    typeof data.simulation_notice === 'string' &&
    hasNumberField(data, 'conversation_id') &&
    typeof data.session_reference === 'string' &&
    typeof data.current_state === 'string' &&
    typeof data.status === 'string' &&
    typeof data.is_terminal === 'boolean' &&
    typeof data.created_at === 'string' &&
    typeof data.updated_at === 'string' &&
    Array.isArray(data.messages) &&
    data.messages.every(isOpsMessageItem) &&
    Array.isArray(data.events) &&
    data.events.every(isOpsEventItem) &&
    Array.isArray(data.transaction_candidates) &&
    Array.isArray(data.draft_history) &&
    Array.isArray(data.confirmations) &&
    Array.isArray(data.processing_records)
  );
}

function extractApiErrorDetail(
  payload: unknown,
): { code: string | null; message: string | null } {
  if (!isPlainObject(payload)) {
    return { code: null, message: null };
  }
  const errObj = (payload as Partial<ApiErrorPayload>).error;
  if (!isPlainObject(errObj)) {
    return { code: null, message: null };
  }
  return {
    code: typeof errObj.code === 'string' ? errObj.code : null,
    message: typeof errObj.message === 'string' ? errObj.message : null,
  };
}

function buildQueryString(params?: object): string {
  if (!params) {
    return '';
  }
  const searchParams = new URLSearchParams();
  for (const [key, rawValue] of Object.entries(params)) {
    if (rawValue === undefined || rawValue === null) {
      continue;
    }
    const text = String(rawValue).trim();
    if (!text) {
      continue;
    }
    searchParams.set(key, text);
  }
  const serialized = searchParams.toString();
  return serialized ? `?${serialized}` : '';
}

export interface OpsRequestOptions {
  signal?: AbortSignal;
  baseUrl?: string;
}

async function requestOpsJson<T>(
  path: string,
  apiKey: string,
  validateShape: (data: unknown) => data is T,
  params?: object,
  options: OpsRequestOptions = {},
): Promise<T> {
  const trimmedKey = apiKey.trim();
  if (!trimmedKey) {
    throw new OpsApiError(
      'unauthorized',
      401,
      'OPS_UNAUTHORIZED',
      'Operations authorization required.',
    );
  }

  const baseUrl = getApiBaseUrl(options.baseUrl);
  const url = `${baseUrl}${path}${buildQueryString(params)}`;

  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      headers: {
        Accept: 'application/json',
        Authorization: `Bearer ${trimmedKey}`,
      },
      credentials: 'omit',
      cache: 'no-store',
      signal: options.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err;
    }
    if (err instanceof Error && err.name === 'AbortError') {
      throw err;
    }
    throw new OpsApiError(
      'network',
      null,
      'NETWORK_ERROR',
      'Unable to reach the DisputeLine operations backend. Verify the API server is running.',
    );
  }

  let parsedBody: unknown = null;
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.toLowerCase().includes('application/json') || response.ok) {
    try {
      parsedBody = await response.json();
    } catch {
      throw new OpsApiError(
        'malformed',
        response.status,
        'MALFORMED_RESPONSE',
        'Operations backend returned an unreadable or non-JSON response.',
      );
    }
  } else {
    try {
      const text = await response.text();
      if (text) {
        parsedBody = JSON.parse(text);
      }
    } catch {
      parsedBody = null;
    }
  }

  if (!response.ok) {
    const { code, message } = extractApiErrorDetail(parsedBody);
    if (response.status === 401) {
      throw new OpsApiError(
        'unauthorized',
        401,
        code ?? 'OPS_UNAUTHORIZED',
        'Operations API key is invalid or unauthorized. Please authenticate again.',
      );
    }
    if (response.status === 503 && code === 'OPS_NOT_CONFIGURED') {
      throw new OpsApiError(
        'not_configured',
        503,
        'OPS_NOT_CONFIGURED',
        'Operations authentication is not configured on the backend (OPS_API_KEY missing).',
      );
    }
    if (
      response.status === 502 ||
      response.status === 503 ||
      response.status === 504
    ) {
      throw new OpsApiError(
        'unavailable',
        response.status,
        code ?? 'SERVICE_UNAVAILABLE',
        message ?? 'DisputeLine operations backend is temporarily unavailable.',
      );
    }
    if (response.status === 404) {
      throw new OpsApiError(
        'not_found',
        404,
        code ?? 'NOT_FOUND',
        message ?? 'Requested operations resource was not found.',
      );
    }
    if (response.status === 422) {
      throw new OpsApiError(
        'validation',
        422,
        code ?? 'INVALID_OPS_QUERY',
        message ?? 'Operations request validation failed.',
      );
    }
    throw new OpsApiError(
      'http',
      response.status,
      code ?? 'HTTP_ERROR',
      message ?? `Operations request failed with status ${response.status}.`,
    );
  }

  if (!validateShape(parsedBody)) {
    throw new OpsApiError(
      'malformed',
      response.status,
      'MALFORMED_RESPONSE',
      'Operations backend returned an unexpected payload structure.',
    );
  }

  return parsedBody;
}

export const opsApiClient = {
  getDashboard(
    apiKey: string,
    options?: OpsRequestOptions,
  ): Promise<OpsDashboardResponse> {
    return requestOpsJson(
      '/api/v1/ops/dashboard',
      apiKey,
      isDashboardResponse,
      undefined,
      options,
    );
  },

  listCases(
    apiKey: string,
    params?: OpsCaseListParams,
    options?: OpsRequestOptions,
  ): Promise<OpsCaseListResponse> {
    return requestOpsJson(
      '/api/v1/ops/cases',
      apiKey,
      (data): data is OpsCaseListResponse =>
        isPaginatedResponse(data) &&
        typeof (data as Record<string, unknown>).simulation_notice === 'string' &&
        ((data as Record<string, unknown>).items as unknown[]).every(isCaseSummary),
      params,
      options,
    );
  },

  getCaseDetail(
    apiKey: string,
    caseReference: string,
    options?: OpsRequestOptions,
  ): Promise<OpsCaseDetailResponse> {
    const cleanedRef = caseReference.trim();
    if (!cleanedRef) {
      return Promise.reject(
        new OpsApiError(
          'validation',
          null,
          'INVALID_CASE_REFERENCE',
          'Case reference must not be blank.',
        ),
      );
    }
    return requestOpsJson(
      `/api/v1/ops/cases/${encodeURIComponent(cleanedRef)}`,
      apiKey,
      isCaseDetailResponse,
      undefined,
      options,
    );
  },

  listConversations(
    apiKey: string,
    params?: OpsConversationListParams,
    options?: OpsRequestOptions,
  ): Promise<OpsConversationListResponse> {
    return requestOpsJson(
      '/api/v1/ops/conversations',
      apiKey,
      (data): data is OpsConversationListResponse =>
        isPaginatedResponse(data) &&
        ((data as Record<string, unknown>).items as unknown[]).every(
          isConversationSummary,
        ),
      params,
      options,
    );
  },

  getConversationDetail(
    apiKey: string,
    conversationId: number,
    params?: OpsConversationDetailParams,
    options?: OpsRequestOptions,
  ): Promise<OpsConversationDetailResponse> {
    if (!Number.isInteger(conversationId) || conversationId <= 0) {
      return Promise.reject(
        new OpsApiError(
          'validation',
          null,
          'INVALID_CONVERSATION_ID',
          'Conversation ID must be a positive integer.',
        ),
      );
    }
    return requestOpsJson(
      `/api/v1/ops/conversations/${encodeURIComponent(String(conversationId))}`,
      apiKey,
      isConversationDetailResponse,
      params,
      options,
    );
  },

  listConversationEvents(
    apiKey: string,
    conversationId: number,
    params?: OpsEventListParams,
    options?: OpsRequestOptions,
  ): Promise<OpsEventListResponse> {
    if (!Number.isInteger(conversationId) || conversationId <= 0) {
      return Promise.reject(
        new OpsApiError(
          'validation',
          null,
          'INVALID_CONVERSATION_ID',
          'Conversation ID must be a positive integer.',
        ),
      );
    }
    return requestOpsJson(
      `/api/v1/ops/conversations/${encodeURIComponent(String(conversationId))}/events`,
      apiKey,
      (data): data is OpsEventListResponse =>
        isPaginatedResponse(data) &&
        hasNumberField(data as Record<string, unknown>, 'conversation_id') &&
        ((data as Record<string, unknown>).items as unknown[]).every(isOpsEventItem),
      params,
      options,
    );
  },

  listEvents(
    apiKey: string,
    params?: OpsGlobalEventListParams,
    options?: OpsRequestOptions,
  ): Promise<OpsGlobalEventListResponse> {
    if (
      params?.conversation_id !== undefined &&
      (!Number.isInteger(params.conversation_id) || params.conversation_id <= 0)
    ) {
      return Promise.reject(
        new OpsApiError(
          'validation',
          null,
          'INVALID_CONVERSATION_ID',
          'Conversation ID must be a positive integer.',
        ),
      );
    }
    return requestOpsJson(
      '/api/v1/ops/events',
      apiKey,
      (data): data is OpsGlobalEventListResponse =>
        isPaginatedResponse(data) &&
        ((data as Record<string, unknown>).items as unknown[]).every(isOpsEventItem),
      params,
      options,
    );
  },

  listProcessingRecords(
    apiKey: string,
    params?: OpsProcessingListParams,
    options?: OpsRequestOptions,
  ): Promise<OpsProcessingListResponse> {
    return requestOpsJson(
      '/api/v1/ops/processing',
      apiKey,
      (data): data is OpsProcessingListResponse =>
        isPaginatedResponse(data) &&
        ((data as Record<string, unknown>).items as unknown[]).every(
          isProcessingRecordItem,
        ),
      params,
      options,
    );
  },
};
