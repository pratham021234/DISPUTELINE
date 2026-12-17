export type DecimalString = string | number;

export interface ApiErrorDetail {
  code: string;
  message: string;
  details?: Record<string, unknown>;
}

export interface ApiErrorPayload {
  error: ApiErrorDetail;
}

export interface OpsDashboardResponse {
  simulation_notice: string;
  total_conversations: number;
  nonterminal_conversations: number;
  conversations_by_state: Record<string, number>;
  total_cases: number;
  cases_by_status: Record<string, number>;
  total_transaction_searches: number;
  confirmations_by_status: Record<string, number>;
  pending_confirmations: number;
  total_agent_events: number;
  total_processing_attempts: number;
  failed_processing_attempts: number;
  active_processing_records: number;
  unresolved_failed_processing_records: number;
  failed_understanding_attempts: number;
  validation_failures: number;
  unique_conversations_with_failures: number;
  processing_records_by_status: Record<string, number>;
  metric_definitions: Record<string, string>;
}

export interface OpsEventItem {
  event_id: number;
  conversation_id: number;
  session_reference: string;
  event_type: string;
  event_status: string;
  input_summary: string | null;
  output_summary: string | null;
  error_code: string | null;
  duration_ms: number | null;
  created_at: string;
}

export interface OpsDraftTransactionSnapshot {
  transaction_reference: string;
  merchant: string;
  amount: DecimalString;
  currency: string;
  payment_method: string;
  transaction_date: string;
  status: string;
  description: string;
}

export interface OpsCaseSummary {
  case_reference: string;
  status: string;
  is_simulated: boolean;
  simulation_notice: string;
  issue_category: string;
  disputed_amount: DecimalString | null;
  currency: string | null;
  confirmed_draft_version: number | null;
  draft_reference: string | null;
  conversation_id: number;
  session_reference: string;
  merchant: string | null;
  transaction_reference: string | null;
  created_at: string;
  confirmed_at: string | null;
}

export interface OpsCaseListResponse {
  simulation_notice: string;
  items: OpsCaseSummary[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface OpsCaseDetailResponse {
  case_reference: string;
  status: string;
  is_simulated: boolean;
  simulation_notice: string;
  created_at: string;
  confirmed_at: string | null;
  conversation_id: number;
  session_reference: string;
  draft_id: number | null;
  draft_reference: string | null;
  confirmed_draft_version: number | null;
  issue_category: string;
  disputed_amount: DecimalString | null;
  currency: string | null;
  requested_resolution: string | null;
  explanation: string;
  structured_summary: string | null;
  transaction_snapshot: OpsDraftTransactionSnapshot | null;
  lifecycle_events: OpsEventItem[];
}

export interface OpsConversationSummary {
  conversation_id: number;
  session_reference: string;
  current_state: string;
  status: string;
  is_terminal: boolean;
  created_at: string;
  updated_at: string;
  message_count: number;
  event_count: number;
  has_case: boolean;
  case_reference: string | null;
}

export interface OpsConversationListResponse {
  items: OpsConversationSummary[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface OpsMessageItem {
  message_id: number;
  role: string;
  content: string;
  created_at: string;
}

export interface OpsCandidateItem {
  candidate_id: number;
  search_reference: string;
  candidate_status: string;
  match_score: DecimalString;
  match_reasons: string[];
  transaction_reference: string;
  merchant: string;
  amount: DecimalString;
  currency: string;
  payment_method: string;
  transaction_date: string;
  transaction_status: string;
  created_at: string;
  selected_at: string | null;
}

export interface OpsDraftHistoryItem {
  draft_id: number;
  draft_reference: string | null;
  draft_version: number;
  status: string;
  issue_category: string;
  explanation: string;
  structured_summary: string | null;
  expected_outcome: string | null;
  actual_outcome: string | null;
  timeline_details: string | null;
  merchant_contacted: boolean | null;
  merchant_contact_details: string | null;
  refund_reversal_details: string | null;
  requested_resolution: string | null;
  missing_or_unknown_fields: string[];
  field_provenance: Record<string, unknown>;
  transaction_snapshot: OpsDraftTransactionSnapshot | null;
  created_at: string;
  updated_at: string;
}

export interface OpsConfirmationItem {
  confirmation_id: number;
  draft_id: number;
  draft_version: number;
  status: string;
  dispute_case_id: number | null;
  created_at: string;
  expires_at: string;
  confirmed_at: string | null;
  cancelled_at: string | null;
  invalidated_at: string | null;
}

export interface OpsConversationContextView {
  context_version: number;
  issue_category: string | null;
  merchant: string | null;
  amount: DecimalString | null;
  currency: string | null;
  transaction_date: string | null;
  payment_method: string | null;
  description: string | null;
  fields_requiring_clarification: string[];
  field_provenance: Record<string, unknown>;
  latest_customer_message_id: number | null;
  updated_at: string;
}

export interface OpsProcessingRecordItem {
  process_id: number;
  conversation_id: number;
  session_reference: string;
  message_id: number;
  message_reference: string;
  status: string;
  attempt_count: number;
  context_version: number | null;
  response_type: string | null;
  result_state: string | null;
  assistant_message_id: number | null;
  search_reference: string | null;
  error_code: string | null;
  processing_started_at: string | null;
  lease_expires_at: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface OpsConversationDetailResponse {
  simulation_notice: string;
  conversation_id: number;
  session_reference: string;
  current_state: string;
  status: string;
  is_terminal: boolean;
  created_at: string;
  updated_at: string;
  extracted_context: OpsConversationContextView | null;
  case: OpsCaseSummary | null;
  messages: OpsMessageItem[];
  messages_total: number;
  messages_limit: number;
  messages_offset: number;
  messages_has_more: boolean;
  transaction_candidates: OpsCandidateItem[];
  transaction_candidates_total: number;
  transaction_candidates_has_more: boolean;
  draft_history: OpsDraftHistoryItem[];
  draft_history_total: number;
  draft_history_has_more: boolean;
  confirmations: OpsConfirmationItem[];
  confirmations_total: number;
  confirmations_has_more: boolean;
  events: OpsEventItem[];
  events_total: number;
  events_limit: number;
  events_offset: number;
  events_has_more: boolean;
  processing_records: OpsProcessingRecordItem[];
  processing_records_total: number;
  processing_records_has_more: boolean;
}

export interface OpsEventListResponse {
  conversation_id: number;
  session_reference: string;
  items: OpsEventItem[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface OpsProcessingListResponse {
  items: OpsProcessingRecordItem[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface OpsCaseListParams {
  limit?: number;
  offset?: number;
  case_reference?: string;
  status?: string;
  issue_category?: string;
  created_from?: string;
  created_to?: string;
  sort_by?: 'created_at' | 'confirmed_at' | 'disputed_amount' | 'case_reference';
  sort_order?: 'asc' | 'desc';
}

export interface OpsConversationListParams {
  limit?: number;
  offset?: number;
  state?: string;
  session_reference?: string;
  created_from?: string;
  created_to?: string;
  sort_by?: 'created_at' | 'updated_at' | 'id';
  sort_order?: 'asc' | 'desc';
}

export interface OpsConversationDetailParams {
  message_limit?: number;
  message_offset?: number;
  event_limit?: number;
  event_offset?: number;
}

export interface OpsEventListParams {
  limit?: number;
  offset?: number;
  event_type?: string;
  event_status?: string;
}

export const PERSISTED_EVENT_TYPES = [
  'CONVERSATION_CREATED',
  'MESSAGE_RECEIVED',
  'STATE_TRANSITION',
  'VALIDATION_FAILED',
  'TRANSACTION_SEARCH_STARTED',
  'TRANSACTION_SEARCH_COMPLETED',
  'TRANSACTION_SEARCH_EMPTY',
  'TRANSACTION_SELECTED',
  'UNDERSTANDING_STARTED',
  'UNDERSTANDING_COMPLETED',
  'UNDERSTANDING_FAILED',
  'INVALID_MODEL_OUTPUT',
  'ORCHESTRATION_STARTED',
  'ORCHESTRATION_LEASE_RECOVERED',
  'ORCHESTRATION_LEASE_EXPIRED',
  'ORCHESTRATION_COMPLETED',
  'ORCHESTRATION_FAILED',
  'CONTEXT_UPDATED',
  'CLARIFICATION_REQUESTED',
  'TRANSACTION_SEARCH_TRIGGERED',
  'TRANSACTION_CANDIDATES_PRESENTED',
  'NO_TRANSACTIONS_FOUND',
  'EXPLANATION_COLLECTED',
  'DRAFT_PREPARED',
  'DRAFT_CORRECTED',
  'CONFIRMATION_REQUESTED',
  'CONFIRMATION_CONFIRMED',
  'CONFIRMATION_CANCELLED',
  'CONFIRMATION_INVALIDATED',
  'CONFIRMATION_EXPIRED',
  'DISPUTE_CASE_CREATED',
] as const;

export interface OpsGlobalEventListParams {
  limit?: number;
  offset?: number;
  event_type?: string;
  event_status?: string;
  conversation_id?: number;
  created_from?: string;
  created_to?: string;
}

export interface OpsGlobalEventListResponse {
  items: OpsEventItem[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface OpsProcessingListParams {
  limit?: number;
  offset?: number;
  status?: string;
  conversation_id?: number;
  has_error?: boolean;
}
