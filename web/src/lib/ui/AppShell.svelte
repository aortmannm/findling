<script lang="ts">
import type { Snippet } from "svelte";
import { page } from "$app/state";
import { app } from "../app.svelte.ts";
import { offlineCopy } from "../offlineCopy.svelte.ts";
import { percentDone } from "../progress.ts";
import Icon, { type IconName } from "./Icon.svelte";
import Logo from "./Logo.svelte";
import OfflineBanner from "./OfflineBanner.svelte";
import OfflineStatus from "./OfflineStatus.svelte";
import ThemeToggle from "./ThemeToggle.svelte";

let { children }: { children: Snippet } = $props();

interface NavItem {
  href: string;
  label: string;
  short: string;
  icon: IconName;
  count?: number;
  kbd?: string;
}

const items = $derived<NavItem[]>([
  { href: "/", label: "Search", short: "Search", icon: "search", kbd: "/" },
  { href: "/workspaces/", label: "Workspaces", short: "Spaces", icon: "briefcase" },
  { href: "/notes/", label: "Notes", short: "Notes", icon: "note" },
  {
    href: "/offline/",
    label: "Kept offline",
    short: "Offline",
    icon: "download",
    count: offlineCopy.kept.length,
  },
  {
    href: "/setup/",
    label: "Sources",
    short: "Sources",
    icon: "list" as const,
    count: app.sources.length,
  },
  { href: "/account/", label: "Account", short: "Account", icon: "user" },
]);

/** One short line for the sidebar: the running sync and how far it got, or how many run. */
const syncLine = $derived.by(() => {
  const running = app.syncing;
  if (running.length > 1) return `Syncing ${running.length} sources…`;
  const [first] = running;
  if (!first?.progress) return "";
  const { progress } = first;
  const percent = percentDone(progress);
  const amount = percent === null ? `${progress.done.toLocaleString()} done` : `${percent}%`;
  return `Syncing ${first.label}… ${amount}`;
});

const initials = $derived((app.account?.username ?? "").slice(0, 2).toUpperCase());

function current(href: string): boolean {
  return page.url.pathname === href;
}
</script>

<div class="shell">
  <aside class="sidebar" aria-label="Main">
    <a class="brand" href="/" aria-label="Findling, search">
      <span class="full"><Logo size={26} /></span>
      <span class="mini"><Logo size={30} wordmark={false} /></span>
    </a>
    <nav>
      {#each items as item (item.href)}
        <a
          href={item.href}
          class="nav-item"
          aria-current={current(item.href) ? "page" : undefined}
          title={item.label}
        >
          <Icon name={item.icon} />
          <span class="text">{item.label}</span>
          {#if item.kbd}<kbd class="hint">{item.kbd}</kbd>{/if}
          {#if item.count}<span class="count num">{item.count}</span>{/if}
        </a>
      {/each}
    </nav>
    <div class="tools"><ThemeToggle /></div>
    <div class="foot">
      {#if syncLine}
        <a class="syncing num" href="/setup/">
          <span class="pulse" aria-hidden="true"></span><span class="sync-text">{syncLine}</span>
        </a>
      {/if}
      <OfflineStatus compact />
    </div>
  </aside>

  <header class="topbar">
    <a href="/" aria-label="Findling, search"><Logo size={26} /></a>
    <span class="top-actions">
      <ThemeToggle />
      <a href="/account/" class="avatar" aria-label="Account">{initials || "?"}</a>
    </span>
  </header>

  <main class="content">
    <OfflineBanner />
    {@render children()}
  </main>

  <nav class="tabbar" aria-label="Main">
    {#each items as item (item.href)}
      <a href={item.href} class="tab" aria-current={current(item.href) ? "page" : undefined}>
        <Icon name={item.icon} size={20} />
        <span>{item.short}</span>
      </a>
    {/each}
  </nav>
</div>

<style>
  .shell {
    min-height: 100dvh;
  }

  /* Phone first: top bar, content, bottom tab bar. */
  .sidebar {
    display: none;
  }
  .topbar {
    position: sticky;
    top: 0;
    z-index: 10;
    display: flex;
    align-items: center;
    justify-content: space-between;
    height: 52px;
    padding: 0 var(--sp-4);
    background: color-mix(in srgb, var(--bg) 92%, transparent);
    backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--line);
  }
  .topbar a:hover {
    text-decoration: none;
  }
  .top-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .tools {
    display: none;
  }
  .avatar {
    display: grid;
    place-items: center;
    width: 32px;
    height: 32px;
    border-radius: 50%;
    background: var(--accent-soft);
    color: var(--accent);
    font-size: var(--t-xs);
    font-weight: 700;
  }
  .content {
    min-width: 0;
    padding: var(--sp-5) var(--sp-4) calc(var(--tabbar) + env(safe-area-inset-bottom) + var(--sp-8));
  }
  .tabbar {
    position: fixed;
    inset: auto 0 0;
    z-index: 10;
    display: flex;
    padding-bottom: env(safe-area-inset-bottom);
    background: var(--surface);
    border-top: 1px solid var(--line);
  }
  .tab {
    flex: 1;
    display: grid;
    justify-items: center;
    align-content: center;
    gap: 2px;
    height: var(--tabbar);
    color: var(--muted);
    font-size: 11px;
    font-weight: 500;
  }
  .tab:hover {
    text-decoration: none;
    color: var(--fg);
  }
  .tab[aria-current="page"] {
    color: var(--accent);
    font-weight: 600;
  }

  /* Tablet: an icon rail. */
  @media (min-width: 700px) {
    .topbar,
    .tabbar {
      display: none;
    }
    .shell {
      display: grid;
      grid-template-columns: var(--rail) minmax(0, 1fr);
    }
    .sidebar {
      position: sticky;
      top: 0;
      display: flex;
      flex-direction: column;
      height: 100dvh;
      padding: var(--sp-4) var(--sp-2);
      background: var(--surface);
      border-right: 1px solid var(--line);
    }
    .brand {
      display: flex;
      justify-content: center;
      margin-bottom: var(--sp-5);
    }
    .brand:hover {
      text-decoration: none;
    }
    .brand .full {
      display: none;
    }
    nav {
      display: grid;
      gap: 2px;
    }
    .nav-item {
      display: flex;
      align-items: center;
      justify-content: center;
      gap: var(--sp-3);
      height: 40px;
      padding: 0 var(--sp-3);
      border-radius: var(--r-sm);
      color: var(--muted);
      font-size: var(--t-md);
      font-weight: 500;
    }
    .nav-item:hover {
      text-decoration: none;
      background: var(--surface-2);
      color: var(--fg);
    }
    .nav-item[aria-current="page"] {
      background: var(--accent-soft);
      color: var(--accent);
      font-weight: 600;
    }
    .nav-item .text,
    .nav-item .hint,
    .nav-item .count,
    .foot {
      display: none;
    }
    .tools {
      display: flex;
      justify-content: center;
      margin-top: auto;
      padding-top: var(--sp-3);
    }
    .content {
      padding: var(--sp-8) var(--sp-6) var(--sp-12);
    }
  }

  /* Desktop: the full sidebar. */
  @media (min-width: 1100px) {
    .shell {
      grid-template-columns: var(--sidebar) minmax(0, 1fr);
    }
    .sidebar {
      padding: var(--sp-5) var(--sp-3);
    }
    .brand {
      justify-content: flex-start;
      padding: 0 var(--sp-3);
    }
    .brand .full {
      display: inline;
    }
    .brand .mini {
      display: none;
    }
    .nav-item {
      justify-content: flex-start;
    }
    .nav-item .text {
      display: inline;
      flex: 1;
    }
    .nav-item .hint,
    .nav-item .count {
      display: inline-block;
    }
    .count {
      color: var(--muted);
      font-size: var(--t-xs);
      font-weight: 500;
    }
    .tools {
      justify-content: flex-start;
      padding: var(--sp-3) var(--sp-1);
    }
    .foot {
      display: block;
      padding: var(--sp-4) var(--sp-3) 0;
      border-top: 1px solid var(--line);
    }
    .content {
      padding: var(--sp-8) var(--sp-8) var(--sp-12);
    }
    .syncing {
      display: flex;
      align-items: center;
      gap: var(--sp-2);
      margin-bottom: var(--sp-3);
      color: var(--muted);
      font-size: var(--t-sm);
    }
    .sync-text {
      min-width: 0;
      overflow: hidden;
      white-space: nowrap;
      text-overflow: ellipsis;
    }
    .syncing:hover {
      text-decoration: none;
      color: var(--fg);
    }
    .pulse {
      flex: none;
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--accent);
      animation: pulse 1.6s ease-in-out infinite;
    }
  }
  @keyframes pulse {
    50% {
      opacity: 0.35;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .pulse {
      animation: none;
    }
  }
</style>
