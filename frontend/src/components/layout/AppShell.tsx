import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { LogOut, Moon, Search, Sun } from 'lucide-react'
import { api, type Me } from '@/lib/api'
import { useTheme } from '@/lib/theme'
import { ALL_NAV, NAV } from '@/lib/nav'
import CommandPalette from '@/components/layout/CommandPalette'
import ErrorBoundary from '@/components/common/ErrorBoundary'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
} from '@/components/ui/sidebar'
import { Separator } from '@/components/ui/separator'

export default function AppShell() {
  const location = useLocation()
  const [me, setMe] = useState<Me | null>(null)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const { theme, setTheme } = useTheme()

  useEffect(() => {
    api<Me>('/api/me').then(setMe).catch(() => {})
  }, [])

  const current = ALL_NAV.find((item) =>
    item.external
      ? false
      : item.to === '/overview'
        ? location.pathname === '/' || location.pathname.startsWith('/overview')
        : item.to === '/feed'
          ? location.pathname.startsWith('/feed')
          : location.pathname.startsWith(item.to),
  )

  const isActive = (item: (typeof ALL_NAV)[number]) =>
    !item.external &&
    (item.to === '/overview'
      ? location.pathname === '/' || location.pathname.startsWith('/overview')
      : item.to === '/feed'
        ? location.pathname.startsWith('/feed')
        : location.pathname.startsWith(item.to))

  return (
    <SidebarProvider>
      <Sidebar collapsible="icon">
        <SidebarHeader>
          <div className="flex items-center gap-2 px-1 py-1">
            <div className="min-w-0 leading-tight">
              <div className="truncate text-[13px] font-semibold">GeNA</div>
              <div className="truncate text-[11px] text-muted-foreground group-data-[collapsible=icon]:hidden">медиа-мониторинг</div>
            </div>
          </div>
        </SidebarHeader>

        <SidebarContent>
          {NAV.map((group) => (
            <SidebarGroup key={group.group}>
              <SidebarGroupLabel>{group.group}</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  {group.items.map((item) => (
                    <SidebarMenuItem key={item.to}>
                      <SidebarMenuButton
                        render={
                          item.external ? (
                            <a href={item.to} />
                          ) : (
                            <NavLink to={item.to} />
                          )
                        }
                        isActive={isActive(item)}
                        tooltip={item.label}
                      >
                        <item.icon />
                        <span>{item.label}</span>
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  ))}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          ))}
        </SidebarContent>

        <SidebarFooter>
          <SidebarMenu>
            <SidebarMenuItem>
              <div className="flex items-center gap-2 rounded-md px-2 py-1.5">
                <div className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-secondary text-[11px] font-semibold">
                  {(me?.full_name || me?.username || '?').slice(0, 1).toUpperCase()}
                </div>
                <div className="min-w-0 flex-1 leading-tight group-data-[collapsible=icon]:hidden">
                  <div className="truncate text-[12.5px]">{me?.full_name || me?.username || '…'}</div>
                  <div className="truncate text-[11px] text-muted-foreground">{me?.username}</div>
                </div>
                <a
                  href="/logout"
                  title="Выйти"
                  className="text-muted-foreground transition-colors hover:text-foreground group-data-[collapsible=icon]:hidden"
                >
                  <LogOut className="h-3.5 w-3.5" />
                </a>
              </div>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarFooter>
        <SidebarRail />
      </Sidebar>

      <SidebarInset className="min-w-0">
        <header className="sticky top-0 z-10 flex h-12 shrink-0 items-center gap-2 border-b border-border bg-background/90 px-3 backdrop-blur">
          <SidebarTrigger className="-ml-1 h-7 w-7" />
          <Separator orientation="vertical" className="mr-0.5 h-4" />
          <h1 className="text-[13px] font-medium">{current?.label ?? 'GeNA'}</h1>

          <div className="ml-auto flex items-center gap-2">
            <button
              onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
              title={theme === 'dark' ? 'Светлая тема' : 'Тёмная тема'}
              className="grid h-7 w-7 place-items-center rounded-md border border-border text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
            >
              {theme === 'dark' ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </button>

            <button
              onClick={() => setPaletteOpen(true)}
              className="hidden items-center gap-2 rounded-md border border-border px-2 py-1 text-[11.5px] text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground md:flex"
            >
              <Search className="h-3.5 w-3.5" />
              Поиск
              <kbd className="rounded border border-border px-1 text-[10px] leading-4">Ctrl K</kbd>
            </button>

            <a href="/logout" className="text-[12px] text-muted-foreground md:hidden">
              Выйти
            </a>
          </div>
        </header>

        <main className="min-w-0 flex-1 px-4 py-5 md:px-6 md:py-6">
          <ErrorBoundary key={location.pathname}>
            <Outlet />
          </ErrorBoundary>
        </main>
      </SidebarInset>

      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    </SidebarProvider>
  )
}
