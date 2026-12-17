export type CustomerWorkflowState =
  | 'GREETING'
  | 'ISSUE_COLLECTION'
  | 'TRANSACTION_SEARCH'
  | 'TRANSACTION_SELECTION'
  | 'EXPLANATION_COLLECTION'
  | 'DRAFT_REVIEW'
  | 'CONFIRMATION'
  | 'COMPLETED'
  | 'CANCELLED'
  | 'ERROR';

export interface CustomerConversationResponse {
  id: number;
  session_reference: string;
  current_state: CustomerWorkflowState | string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface CustomerMessageResponse {
  id: number;
  role: 'customer' | 'assistant' | string;
  content: string;
  created_at: string;
}

export interface CustomerMessageListResponse {
  session_reference: string;
  current_state: CustomerWorkflowState | string;
  status: string;
  messages: CustomerMessageResponse[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export type CustomerProcessResponseType =
  | 'CLARIFICATION_REQUIRED'
  | 'TRANSACTION_CANDIDATES_FOUND'
  | 'NO_TRANSACTIONS_FOUND'
  | 'DRAFT_PREPARED'
  | 'DRAFT_UPDATED'
  | 'PROCESSING_COMPLETED';

export interface CustomerInterpretationSummary {
  issue_category: string | null;
  issue_summary: string;
  extracted_merchant: string | null;
  extracted_amount: string | number | null;
  extracted_currency: string | null;
  extracted_transaction_date: string | null;
  extracted_payment_method: string | null;
  context_version: number;
}

export interface CustomerProcessMessageResponse {
  session_reference: string;
  message_id: number;
  current_state: CustomerWorkflowState | string;
  response_type: CustomerProcessResponseType | string;
  assistant_message: CustomerMessageResponse | null;
  interpretation_summary: CustomerInterpretationSummary | null;
  missing_fields: string[];
  search_reference: string | null;
  transaction_candidates: unknown[];
  dispute_draft: unknown;
  requires_customer_action: boolean;
}

export interface CustomerListMessagesParams {
  limit?: number;
  offset?: number;
}
