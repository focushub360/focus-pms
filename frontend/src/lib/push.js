import { api } from "@/lib/api";

export function isPushSupported() {
  return (
    typeof window !== "undefined" &&
    "Notification" in window &&
    "serviceWorker" in navigator &&
    "PushManager" in window
  );
}

export function getPushPermission() {
  if (!isPushSupported()) return "unsupported";
  return Notification.permission; // "default" | "granted" | "denied"
}

function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

export async function subscribeBrowserPush({ requestPermission = true } = {}) {
  if (!isPushSupported()) {
    return { ok: false, status: "unsupported" };
  }
  let perm = Notification.permission;
  if (perm === "default" && requestPermission) {
    perm = await Notification.requestPermission();
  }
  if (perm !== "granted") {
    return { ok: false, status: perm };
  }
  const reg = await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  const keyRes = await api.get("/push/vapid-public-key");
  const publicKey = keyRes.data?.public_key;
  if (!publicKey) return { ok: false, status: "missing_key" };

  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(publicKey),
    });
  }
  const json = sub.toJSON();
  await api.post("/push/subscribe", {
    endpoint: json.endpoint,
    keys: json.keys || {},
    user_agent: navigator.userAgent || "",
  });
  return { ok: true, status: "granted" };
}

export async function unsubscribeBrowserPush() {
  if (!isPushSupported()) return;
  const reg = await navigator.serviceWorker.getRegistration("/sw.js");
  const sub = reg ? await reg.pushManager.getSubscription() : null;
  const endpoint = sub?.endpoint || null;
  if (sub) {
    await sub.unsubscribe().catch(() => {});
  }
  await api.post("/push/unsubscribe", { endpoint }).catch(() => {});
}
