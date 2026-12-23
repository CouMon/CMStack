// Generated from enabled modules; server permission checks remain authoritative.
import { api, userRole } from '../api'
const declared: {name:string;path:string;label:string;order:number;permission:string|null;roles:string[]}[] = [{"name": "users", "path": "/system/users", "label": "Users", "order": 0, "permission": "users.read", "roles": ["admin"]}, {"name": "rbac", "path": "/system/rbac", "label": "Roles and permissions", "order": 1, "permission": "rbac.read", "roles": ["admin"]}, {"name": "menus", "path": "/system/menus", "label": "Menus", "order": 2, "permission": "menus.manage", "roles": ["admin"]}, {"name": "configuration", "path": "/system/configuration", "label": "System configuration", "order": 3, "permission": "configuration.read", "roles": ["admin"]}, {"name": "dictionaries", "path": "/system/dictionaries", "label": "Data dictionaries", "order": 4, "permission": "dictionaries.read", "roles": ["user", "admin"]}, {"name": "audit", "path": "/system/audit", "label": "Operation audit", "order": 5, "permission": "audit.read", "roles": ["admin"]}]
export async function loadNavigation() {
  const result = await api.GET('/api/v1/system/menus')
  if (!result.data) throw new Error(result.error?.detail ?? 'Unable to load navigation')
  return result.data
}
