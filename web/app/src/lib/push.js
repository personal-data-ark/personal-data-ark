// Notifications on this device: the browser's push subscription, made with the page's push key and
// kept by the page's server (which hands the push sender a card's id alone). On an iPhone this
// works only in the page installed to the home screen, and only after a tap on the page's own
// button (the browser asks then).
import { pushInfo, subscribePush, unsubscribePush } from './api.js';

export function supported() {
  return typeof navigator !== 'undefined' && 'serviceWorker' in navigator
    && typeof window !== 'undefined' && 'PushManager' in window && 'Notification' in window;
}

function keyBytes(base64url) {
  const text = atob(base64url.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (base64url.length % 4)) % 4));
  return Uint8Array.from(text, (c) => c.charCodeAt(0));
}

/** 'unsupported' | 'not-set-up' | 'blocked' | 'on' | 'off' */
export async function pushState() {
  const info = await pushInfo();
  if (!info.available) return 'not-set-up';
  if (!supported()) return 'unsupported';
  if (Notification.permission === 'denied') return 'blocked';
  const registration = await navigator.serviceWorker.ready;
  return (await registration.pushManager.getSubscription()) ? 'on' : 'off';
}

export async function turnOn() {
  const info = await pushInfo();
  if (!info.available || !supported()) return pushState();
  if ((await Notification.requestPermission()) !== 'granted') return 'blocked';
  const registration = await navigator.serviceWorker.ready;
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true, applicationServerKey: keyBytes(info.key),
  });
  const { endpoint, keys } = subscription.toJSON();
  await subscribePush({ endpoint, keys: { p256dh: keys.p256dh, auth: keys.auth } });
  return 'on';
}

export async function turnOff() {
  const registration = await navigator.serviceWorker.ready;
  const subscription = await registration.pushManager.getSubscription();
  if (subscription) {
    await unsubscribePush(subscription.endpoint);
    await subscription.unsubscribe();
  }
  return 'off';
}
