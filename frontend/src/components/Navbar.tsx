"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { api, AuthUser } from "@/lib/api";

export default function Navbar({ title }: { title: string }) {
  const router = useRouter();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [notifications, setNotifications] = useState<any[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [notificationError, setNotificationError] = useState("");

  async function loadNotifications() {
    try {
      const data = await api<{ notifications: any[]; unread_count: number }>("/api/notifications");
      setNotifications(data.notifications);
      setUnreadCount(data.unread_count);
      setNotificationError("");
    } catch (error) {
      setNotificationError(error instanceof Error ? error.message : "Unable to load notifications.");
    }
  }

  useEffect(() => {
    api<AuthUser>("/api/me")
      .then(profile => {
        setUser(profile);
        localStorage.setItem("trustguard_user", JSON.stringify(profile));
        if (profile.role === "CANDIDATE" || profile.role === "ADMIN") void loadNotifications();
      })
      .catch(() => setUser(null));
  }, []);

  useEffect(() => {
    if (user?.role !== "CANDIDATE" && user?.role !== "ADMIN") return;
    const interval = window.setInterval(() => void loadNotifications(), 15000);
    return () => window.clearInterval(interval);
  }, [user]);

  async function openNotification(notification: any) {
    if (!notification.is_read) {
      try {
        await api(`/api/notifications/${notification.id}/read`, { method: "POST", body: "{}" });
        setNotifications(current => current.map(item => item.id === notification.id ? { ...item, is_read: true } : item));
        setUnreadCount(count => Math.max(0, count - 1));
      } catch (error) {
        setNotificationError(error instanceof Error ? error.message : "Unable to mark the notification as read.");
        return;
      }
    }
    setNotificationsOpen(false);
    router.push(user?.role === "CANDIDATE" ? "/candidate" : "/analyst");
  }

  function logout() {
    localStorage.removeItem("trustguard_token");
    localStorage.removeItem("trustguard_user");
    router.push("/login");
  }

  return (
    <header className="navbar">
      <div className="brand"><span className="brand-mark">H</span><div><strong>HEXAWARE</strong><small>TRUSTGUARD</small></div></div>
      <div className="navbar-title">{title}</div>
      <div className="nav-actions">
        {user?.role === "CANDIDATE" && <Link className="nav-link" href="/candidate">Candidate Onboarding</Link>}
        {user?.role === "ANALYST" && <Link className="nav-link" href="/analyst">Reviewer Workbench</Link>}
        {user?.role === "ADMIN" && <><Link className="nav-link" href="/analyst">Analyst Workbench</Link><Link className="nav-link" href="/admin">Admin Console</Link></>}
        {user?.role === "CANDIDATE" && <Link className="nav-link" href="/candidate/profile">Profile & Privacy</Link>}
        {(user?.role === "CANDIDATE" || user?.role === "ADMIN") && <div className="notification-wrap">
          <button className="notification-button" aria-label="Notifications" aria-expanded={notificationsOpen} onClick={() => setNotificationsOpen(open => !open)}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4" /></svg>
            {unreadCount > 0 && <span className="notification-count">{unreadCount > 99 ? "99+" : unreadCount}</span>}
          </button>
          {notificationsOpen && <div className="notification-menu">
            <strong>Recent notifications</strong>
            {notificationError && <p className="notification-error">{notificationError}</p>}
            {notifications.length === 0 && !notificationError && <p className="muted">No notifications yet.</p>}
            {notifications.map(item => <button key={item.id} className={`notification-item ${item.is_read ? "read" : "unread"} ${item.severity === "PRIORITY" ? "priority" : ""}`} onClick={() => void openNotification(item)}>
              <span>{item.title}</span><small>{item.message}</small><time>{new Date(item.created_at).toLocaleString()}</time>
            </button>)}
          </div>}
        </div>}
        {user && <span className={`role-badge ${String(user.role).toLowerCase()}`}>{user.role}</span>}
        <button className="text-button" onClick={logout}>Logout</button>
      </div>
    </header>
  );
}
