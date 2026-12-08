import { useEffect, useState } from 'react'
import type { TaskState } from './api'

export function useTaskStream(taskId: string | null) {
  const [task, setTask] = useState<TaskState | null>(null)

  useEffect(() => {
    setTask(null)
    if (!taskId) return

    const es = new EventSource(`/api/tasks/${taskId}/stream`)
    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data) as TaskState
        setTask(data)
        if (data.status === 'completed' || data.status === 'failed') es.close()
      } catch {
        // ignore malformed event
      }
    }
    es.onerror = () => es.close()

    return () => es.close()
  }, [taskId])

  return task
}
