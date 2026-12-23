// Generated from enabled ModuleManifest v1 declarations.
export const moduleRoutes = [
  { path: "/system/users", name: "users", component: () => import("../modules/users/Page.vue"), meta: { permission: "users.read" } },
  { path: "/system/rbac", name: "rbac", component: () => import("../modules/rbac/Page.vue"), meta: { permission: "rbac.read" } },
  { path: "/system/menus", name: "menus", component: () => import("../modules/menus/Page.vue"), meta: { permission: "menus.manage" } },
  { path: "/system/configuration", name: "configuration", component: () => import("../modules/configuration/Page.vue"), meta: { permission: "configuration.read" } },
  { path: "/system/dictionaries", name: "dictionaries", component: () => import("../modules/dictionaries/Page.vue"), meta: { permission: "dictionaries.read" } },
  { path: "/system/audit", name: "audit", component: () => import("../modules/audit/Page.vue"), meta: { permission: "audit.read" } },
  { path: "/automation/tasks", name: "tasks", component: () => import("../modules/tasks/Page.vue"), meta: { permission: "tasks.read" } },
  { path: "/automation/files", name: "files", component: () => import("../modules/files/Page.vue"), meta: { permission: "files.read" } },
  { path: "/automation/notify", name: "notify", component: () => import("../modules/notify/Page.vue"), meta: { permission: "notify.read" } },
  { path: "/automation/ai", name: "ai", component: () => import("../modules/ai/Page.vue"), meta: { permission: "ai.read" } },
]
