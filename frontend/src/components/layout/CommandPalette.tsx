import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { ExternalLink, LogOut } from 'lucide-react'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandShortcut,
} from '@/components/ui/command'
import { ALL_NAV } from '@/lib/nav'

export default function CommandPalette({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const navigate = useNavigate()

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        onOpenChange(!open)
      }
      if (e.key === 'Escape' && open) {
        onOpenChange(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onOpenChange])

  if (!open) return null

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center px-4 pt-[14vh]">
      <div
        className="absolute inset-0 bg-black/60 backdrop-blur-[2px]"
        onClick={() => onOpenChange(false)}
      />

      <div className="relative w-full max-w-[560px] overflow-hidden rounded-xl border border-border bg-popover shadow-2xl">
        <Command loop>
          <CommandInput autoFocus placeholder="Перейти в раздел или выполнить действие…" />
          <CommandList className="max-h-[340px]">
            <CommandEmpty>Ничего не найдено</CommandEmpty>

            <CommandGroup heading="Разделы">
              {ALL_NAV.map((item) => (
                <CommandItem
                  key={item.to}
                  value={`${item.label} ${item.to}`}
                  onSelect={() => {
                    if (item.external) {
                      window.location.href = item.to
                    } else {
                      navigate(item.to)
                    }
                    onOpenChange(false)
                  }}
                >
                  <item.icon className="mr-2 h-4 w-4 text-muted-foreground" />
                  {item.label}
                </CommandItem>
              ))}
            </CommandGroup>

            <CommandSeparator />

            <CommandGroup heading="Действия">
              <CommandItem
                value="документация docs help"
                onSelect={() => {
                  window.open('/static/docs/index.html', '_blank', 'noopener')
                  onOpenChange(false)
                }}
              >
                <ExternalLink className="mr-2 h-4 w-4 text-muted-foreground" />
                Документация в новой вкладке
                <CommandShortcut>docs</CommandShortcut>
              </CommandItem>
              <CommandItem
                value="выйти logout"
                onSelect={() => {
                  window.location.href = '/logout'
                }}
              >
                <LogOut className="mr-2 h-4 w-4 text-muted-foreground" />
                Выйти из системы
              </CommandItem>
            </CommandGroup>
          </CommandList>
        </Command>
      </div>
    </div>
  )
}
