import {
  Archive,
  BookOpen,
  FileText,
  Focus,
  FolderOpen,
  HelpCircle,
  LayoutDashboard,
  Mail,
  MessageSquare,
  Newspaper,
  Rss,
  Send,
  Settings,
  Tags,
  Users,
  Workflow,
  type LucideIcon,
} from 'lucide-react'

export type NavItem = {
  to: string
  label: string
  icon: LucideIcon
  /** Полная перезагрузка страницы вместо перехода внутри React SPA */
  external?: boolean
}

export const NAV: Array<{ group: string; items: NavItem[] }> = [
  {
    group: 'Работа',
    items: [
      { to: '/overview', label: 'Обзор', icon: LayoutDashboard },
      { to: '/feed', label: 'Лента', icon: Newspaper },
      { to: '/summary', label: 'Сводка', icon: FileText },
      { to: '/reports', label: 'Отчёты', icon: FolderOpen },
      { to: '/focus', label: 'Фокус', icon: Focus },
      { to: '/delivery', label: 'Доставка', icon: Mail },
      { to: '/telegram', label: 'Telegram', icon: Send },
      { to: '/tg-posts', label: 'Посты TG', icon: MessageSquare },
      { to: '/parsers', label: 'Парсеры', icon: Rss },
    ],
  },
  {
    group: 'Обработка',
    items: [
      { to: '/classify', label: 'Классификация', icon: Tags },
      { to: '/pipeline', label: 'Pipeline', icon: Workflow },
      { to: '/knowledge', label: 'База знаний', icon: BookOpen },
    ],
  },
  {
    group: 'Система',
    items: [
      { to: '/archive', label: 'Архив', icon: Archive },
      { to: '/settings', label: 'Настройки', icon: Settings },
      { to: '/admin', label: 'Пользователи', icon: Users },
      { to: '/help', label: 'Документация', icon: HelpCircle },
    ],
  },
]

export const ALL_NAV = NAV.flatMap((group) => group.items)
