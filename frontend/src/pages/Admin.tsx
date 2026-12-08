import { useEffect, useState } from 'react'
import { Loader2, Plus, Trash2, Users } from 'lucide-react'
import { toast } from 'sonner'
import {
  createUser,
  deleteUser,
  getUsers,
  updateUser,
  type UserRow,
} from '@/lib/api'
import PageHeader from '@/components/common/PageHeader'
import EmptyState from '@/components/common/EmptyState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

export default function Admin() {
  const [users, setUsers] = useState<UserRow[]>([])
  const [loading, setLoading] = useState(false)
  const [username, setUsername] = useState('')
  const [fullName, setFullName] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState('user')

  async function load() {
    setLoading(true)
    try {
      const res = await getUsers()
      setUsers(res.users)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  async function add() {
    if (!username.trim() || !password) return
    try {
      await createUser({
        username: username.trim(),
        password,
        full_name: fullName.trim() || username.trim(),
        role,
      })
      setUsername('')
      setFullName('')
      setPassword('')
      setRole('user')
      await load()
      toast.success('Пользователь создан')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function changeRole(u: UserRow, next: string) {
    try {
      await updateUser(u.id, { role: next })
      await load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function toggleActive(u: UserRow) {
    try {
      await updateUser(u.id, { is_active: !u.is_active })
      await load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function resetPassword(u: UserRow) {
    const pwd = window.prompt(`Новый пароль для «${u.username}»`)
    if (!pwd) return
    try {
      await updateUser(u.id, { password: pwd })
      toast.success('Пароль изменён')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function editName(u: UserRow) {
    const name = window.prompt('Новое ФИО', u.full_name)
    if (!name) return
    try {
      await updateUser(u.id, { full_name: name })
      await load()
      toast.success('ФИО обновлено')
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function remove(u: UserRow) {
    if (!window.confirm(`Удалить пользователя «${u.username}»?`)) return
    try {
      await deleteUser(u.id)
      await load()
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader title="Пользователи" description="Доступы и роли">
        <Badge variant="secondary">всего: {users.length}</Badge>
      </PageHeader>

      <div className="mb-3 grid gap-2 rounded-lg border border-border bg-card p-3 md:grid-cols-[1fr_1fr_1fr_120px_auto]">
        <Input placeholder="Логин" value={username} onChange={(e) => setUsername(e.target.value)} className="h-8 text-[12px]" />
        <Input placeholder="ФИО" value={fullName} onChange={(e) => setFullName(e.target.value)} className="h-8 text-[12px]" />
        <Input type="password" placeholder="Пароль" value={password} onChange={(e) => setPassword(e.target.value)} className="h-8 text-[12px]" />
        <select
          value={role}
          onChange={(e) => setRole(e.target.value)}
          className="h-8 rounded-md border border-input bg-transparent px-2 text-[12px]"
        >
          <option value="user">user</option>
          <option value="admin">admin</option>
        </select>
        <Button size="sm" onClick={add} disabled={!username.trim() || !password}>
          <Plus className="h-3.5 w-3.5" />
          Создать
        </Button>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <div className="overflow-x-auto">
        {loading && users.length === 0 ? (
          <div className="flex items-center gap-2 px-3 py-6 text-[12px] text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> Загрузка…
          </div>
        ) : users.length === 0 ? (
          <EmptyState icon={Users} title="Пользователей нет" />
        ) : (
          <table className="w-full min-w-[640px] text-[12.5px]">
            <thead className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-medium">Логин</th>
                <th className="px-3 py-2 font-medium">ФИО</th>
                <th className="px-3 py-2 font-medium">Роль</th>
                <th className="px-3 py-2 font-medium">Статус</th>
                <th className="px-3 py-2 font-medium">Создан</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="border-b border-border/60 transition-colors last:border-b-0 hover:bg-accent/40">
                  <td className="px-3 py-2 font-medium">{u.username}</td>
                  <td className="px-3 py-2 text-muted-foreground">{u.full_name}</td>
                  <td className="px-3 py-2">
                    <select
                      value={u.role}
                      onChange={(e) => changeRole(u, e.target.value)}
                      className="h-7 rounded border border-input bg-transparent px-1.5 text-[12px]"
                    >
                      <option value="user">user</option>
                      <option value="admin">admin</option>
                    </select>
                  </td>
                  <td className="px-3 py-2">
                    <button onClick={() => toggleActive(u)}>
                      <Badge variant={u.is_active ? 'default' : 'secondary'}>
                        {u.is_active ? 'активен' : 'выключен'}
                      </Badge>
                    </button>
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">{u.created_at}</td>
                  <td className="px-3 py-2">
                    <div className="flex justify-end gap-1">
                      <Button variant="ghost" size="sm" onClick={() => editName(u)}>
                        Имя
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => resetPassword(u)}>
                        Пароль
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => remove(u)}>
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        </div>
      </div>
    </>
  )
}
