/** 与 gateway `/api/v1/auth/*` 的响应契约一一对应（见 docs/auth-design.md §3）。 */

export interface User {
  id: string;
  email: string;
  created_at: string;
  email_verified: boolean;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}

export interface MessageResponse {
  status: "accepted";
  message: string;
}

export interface ApiErrorPayload {
  code: string;
  message: string;
  details: string[];
}
