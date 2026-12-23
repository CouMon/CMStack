// Generated from enabled modules; server permission checks remain authoritative.
import { userRole } from '../api'
const declared: {name:string;path:string;label:string;order:number;permission:string|null;roles:string[]}[] = [{"name": "invoices", "path": "/invoices", "label": "Invoices", "order": 0, "permission": "invoices.read", "roles": ["user", "admin"]}]
export async function loadNavigation() {
  return declared.filter(route => !route.permission || route.roles.includes(userRole.value)).sort((a,b) => a.order-b.order)
}
