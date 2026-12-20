export interface Organization {
  id: string;
  name: string;
  slug: string;
  is_active: boolean;
  created_at: string;
}

export interface User {
  id: string;
  organization_id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  roles: string[];
  permissions: string[];
  created_at: string;
}

export interface AuthUserResponse {
  user: User;
  organization: Organization;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: User;
  organization: Organization;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface RegisterOrganizationPayload {
  organization_name: string;
  organization_slug?: string;
  admin_full_name: string;
  admin_email: string;
  admin_password: string;
}

export interface HealthResponse {
  status: string;
  database: string;
}
