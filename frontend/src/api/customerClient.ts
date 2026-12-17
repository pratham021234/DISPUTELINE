import type {
  CustomerConversationResponse,
  CustomerListMessagesParams,
  CustomerMessageListResponse,
  CustomerMessageResponse,
  CustomerProcessMessageResponse,
} from './customerTypes';

export type CustomerApiErrorKind =
  | 'validation'
  | 'not_found'
  | 'conflict'
  | 'unavailable'
  | 'timeout'
  | 'network'
  | 'malformed'
  | 'http';

export class CustomerApiError extends Error {
  public readonly kind: CustomerApiErrorKind;
  public readonly status: number | null;
  public readonly code: string;

  constructor(
    kind: CustomerApiErrorKind,
    status: number | null,
    code: string,
    message: string,
  ) {
    super(message);
    this.name = 'CustomerApiError';
    this.kind = kind;
    this.status = status;
    this.code = code;
  }
}

export interface CustomerRequestOptions {
  signal?: AbortSignal;
  baseUrl?: string;
  timeoutMs?: number;
}

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000';
const DEFAULT_REQUEST_TIMEOUT_MS = 25000;

export function getCustomerApiBaseUrl(overrideBaseUrl?: string): string {
  const configured =
    overrideBaseUrl ??
    (import.meta.env.VITE_API_BASE_URL as string | undefined) ??
    DEFAULT_API_BASE_URL;
  return configured.replace(/\/+$/, '');
}

export function validateSessionReference(rawReference: string): string {
  const trimmed = rawReference.trim();
  if (!trimmed || trimmed.length > 128 || /\s/.test(trimmed)) {
    throw new CustomerApiError(
      'validation',
      null,
      'INVALID_SESSION_REFERENCE',
      'Enter a valid conversation session reference without spaces.',
    );
  }
  return trimmed;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function hasNumberField(obj: Record<string, unknown>, key: string): boolean {
  return typeof obj[key] === 'number' && Number.isFinite(obj[key]);
}

function isConversationResponse(
  data: unknown,
): data is CustomerConversationResponse {
  if (!isPlainObject(data)) {
    return false;
  }
  return (
    hasNumberField(data, 'id') &&
    typeof data.session_reference === 'string' &&
    data.session_reference.length > 0 &&
    typeof data.current_state === 'string' &&
    typeof data.status === 'string' &&
    typeof data.created_at === 'string' &&
    typeof data.updated_at === 'string'
  );
}

function isMessageResponse(data: unknown): data is CustomerMessageResponse {
  if (!isPlainObject(data)) {
    return false;
  }
  return (
    hasNumberField(data, 'id') &&
    typeof data.role === 'string' &&
    typeof data.content === 'string' &&
    typeof data.created_at === 'string'
  );
}

function isMessageListResponse(
  data: unknown,
): data is CustomerMessageListResponse {
  if (!isPlainObject(data)) {
    return false;
  }
  return (
    typeof data.session_reference === 'string' &&
    typeof data.current_state === 'string' &&
    typeof data.status === 'string' &&
    Array.isArray(data.messages) &&
    data.messages.every(isMessageResponse) &&
    hasNumberField(data, 'total') &&
    hasNumberField(data, 'limit') &&
    hasNumberField(data, 'offset') &&
    typeof data.has_more === 'boolean'
  );
}

function isProcessMessageResponse(
  data: unknown,
): data is CustomerProcessMessageResponse {
  if (!isPlainObject(data)) {
    return false;
  }
  const validAssistant =
    data.assistant_message === null ||
    data.assistant_message === undefined ||
    isMessageResponse(data.assistant_message);
  return (
    typeof data.session_reference === 'string' &&
    hasNumberField(data, 'message_id') &&
    typeof data.current_state === 'string' &&
    typeof data.response_type === 'string' &&
    validAssistant &&
    typeof data.requires_customer_action === 'boolean'
  );
}

interface ExtractedErrorDetail {
  code: string | null;
  message: string | null;
}

function extractSafeErrorDetail(payload: unknown): ExtractedErrorDetail {
  if (!isPlainObject(payload) || !isPlainObject(payload.error)) {
    return { code: null, message: null };
  }
  const errObj = payload.error;
  return {
    code: typeof errObj.code === 'string' ? errObj.code : null,
    message: typeof errObj.message === 'string' ? errObj.message : null,
  };
}

function buildErrorForStatus(
  status: number,
  detail: ExtractedErrorDetail,
): CustomerApiError {
  if (status === 404) {
    return new CustomerApiError(
      'not_found',
      404,
      detail.code ?? 'CONVERSATION_NOT_FOUND',
      detail.message ??
        'We could not find a conversation matching that session reference.',
    );
  }
  if (status === 409) {
    return new CustomerApiError(
      'conflict',
      409,
      detail.code ?? 'CONFLICT',
      detail.message ??
        'This conversation cannot accept new updates in its current state.',
    );
  }
  if (status === 422 || status === 400) {
    return new CustomerApiError(
      'validation',
      status,
      detail.code ?? 'VALIDATION_FAILED',
      detail.message ?? 'Please check your input and try again.',
    );
  }
  if (status === 502 || status === 503 || status === 504) {
    return new CustomerApiError(
      'unavailable',
      status,
      detail.code ?? 'SERVICE_UNAVAILABLE',
      detail.message ??
        'The DisputeLine assistant service is temporarily unavailable. Please try again shortly.',
    );
  }
  return new CustomerApiError(
    'http',
    status,
    detail.code ?? `HTTP_${status}`,
    detail.message ?? 'Unable to complete your request. Please try again.',
  );
}

async function requestCustomerJson<T>(
  method: 'GET' | 'POST',
  path: string,
  validateShape: (data: unknown) => data is T,
  body?: Record<string, unknown>,
  options: CustomerRequestOptions = {},
): Promise<T> {
  const baseUrl = getCustomerApiBaseUrl(options.baseUrl);
  const url = `${baseUrl}${path}`;
  const timeoutMs = options.timeoutMs ?? DEFAULT_REQUEST_TIMEOUT_MS;

  const controller = new AbortController();
  let timedOut = false;

  const handleExternalAbort = () => {
    controller.abort();
  };

  if (options.signal) {
    if (options.signal.aborted) {
      controller.abort();
    } else {
      options.signal.addEventListener('abort', handleExternalAbort, {
        once: true,
      });
    }
  }

  const timerId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: {
        Accept: 'application/json',
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      credentials: 'omit',
      cache: 'no-store',
      signal: controller.signal,
    });
  } catch (err) {
    if (timedOut) {
      throw new CustomerApiError(
        'timeout',
        null,
        'REQUEST_TIMEOUT',
        'The request timed out before receiving a response from the server.',
      );
    }
    if (
      (err instanceof DOMException && err.name === 'AbortError') ||
      (err instanceof Error && err.name === 'AbortError')
    ) {
      throw err;
    }
    throw new CustomerApiError(
      'network',
      null,
      'NETWORK_ERROR',
      'Unable to reach the DisputeLine backend. Check your connection and try again.',
    );
  } finally {
    window.clearTimeout(timerId);
    if (options.signal) {
      options.signal.removeEventListener('abort', handleExternalAbort);
    }
  }

  let parsedBody: unknown = null;
  const contentType = response.headers.get('content-type') ?? '';
  if (contentType.includes('application/json')) {
    try {
      parsedBody = await response.json();
    } catch {
      throw new CustomerApiError(
        'malformed',
        response.status,
        'MALFORMED_JSON',
        'The server returned an unreadable JSON response.',
      );
    }
  }

  if (!response.ok) {
    const detail = extractSafeErrorDetail(parsedBody);
    throw buildErrorForStatus(response.status, detail);
  }

  if (!validateShape(parsedBody)) {
    throw new CustomerApiError(
      'malformed',
      response.status,
      'MALFORMED_RESPONSE',
      'The server returned an unexpected response structure.',
    );
  }

  return parsedBody;
}

export const customerApiClient = {
  createConversation(
    options?: CustomerRequestOptions,
  ): Promise<CustomerConversationResponse> {
    return requestCustomerJson(
      'POST',
      '/api/v1/conversations',
      isConversationResponse,
      undefined,
      options,
    );
  },

  getConversation(
    sessionReference: string,
    options?: CustomerRequestOptions,
  ): Promise<CustomerConversationResponse> {
    let validRef: string;
    try {
      validRef = validateSessionReference(sessionReference);
    } catch (err) {
      return Promise.reject(err);
    }
    return requestCustomerJson(
      'GET',
      `/api/v1/conversations/${encodeURIComponent(validRef)}`,
      isConversationResponse,
      undefined,
      options,
    );
  },

  listMessages(
    sessionReference: string,
    params: CustomerListMessagesParams = {},
    options?: CustomerRequestOptions,
  ): Promise<CustomerMessageListResponse> {
    let validRef: string;
    try {
      validRef = validateSessionReference(sessionReference);
    } catch (err) {
      return Promise.reject(err);
    }
    const query = new URLSearchParams();
    if (params.limit !== undefined) {
      query.set('limit', String(params.limit));
    }
    if (params.offset !== undefined) {
      query.set('offset', String(params.offset));
    }
    const qs = query.toString();
    return requestCustomerJson(
      'GET',
      `/api/v1/conversations/${encodeURIComponent(validRef)}/messages${qs ? `?${qs}` : ''}`,
      isMessageListResponse,
      undefined,
      options,
    );
  },

  sendMessage(
    sessionReference: string,
    content: string,
    options?: CustomerRequestOptions,
  ): Promise<CustomerMessageResponse> {
    let validRef: string;
    try {
      validRef = validateSessionReference(sessionReference);
    } catch (err) {
      return Promise.reject(err);
    }
    const trimmed = content.trim();
    if (!trimmed) {
      return Promise.reject(
        new CustomerApiError(
          'validation',
          null,
          'EMPTY_MESSAGE',
          'Please enter a message before sending.',
        ),
      );
    }
    return requestCustomerJson(
      'POST',
      `/api/v1/conversations/${encodeURIComponent(validRef)}/messages`,
      isMessageResponse,
      { role: 'customer', content: trimmed },
      options,
    );
  },

  processMessage(
    sessionReference: string,
    messageId: number,
    options?: CustomerRequestOptions,
  ): Promise<CustomerProcessMessageResponse> {
    let validRef: string;
    try {
      validRef = validateSessionReference(sessionReference);
    } catch (err) {
      return Promise.reject(err);
    }
    if (!Number.isInteger(messageId) || messageId <= 0) {
      return Promise.reject(
        new CustomerApiError(
          'validation',
          null,
          'INVALID_MESSAGE_ID',
          'A persisted message reference is required for processing.',
        ),
      );
    }
    return requestCustomerJson(
      'POST',
      `/api/v1/conversations/${encodeURIComponent(validRef)}/process`,
      isProcessMessageResponse,
      { message_id: messageId },
      options,
    );
  },
};
