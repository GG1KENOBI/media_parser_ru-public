import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

export default function ReportsChart({
  data,
  theme,
}: {
  data: Array<{ label: string; count: number }>
  theme: 'dark' | 'light'
}) {
  const dark = theme === 'dark'
  const grid = dark ? '#26282c' : '#e5e7eb'
  const tick = dark ? '#8A8F98' : '#6b7280'
  const tooltipBg = dark ? '#121316' : '#ffffff'
  const tooltipBorder = dark ? '#2a2d31' : '#e5e7eb'
  const tooltipText = dark ? '#F7F8F8' : '#111827'

  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
        <defs>
          <linearGradient id="fillReports" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#5E6AD2" stopOpacity={0.35} />
            <stop offset="100%" stopColor="#5E6AD2" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={grid} vertical={false} strokeDasharray="3 3" />
        <XAxis
          dataKey="label"
          tick={{ fill: tick, fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          interval={1}
        />
        <YAxis
          allowDecimals={false}
          tick={{ fill: tick, fontSize: 10 }}
          axisLine={false}
          tickLine={false}
          width={26}
        />
        <Tooltip
          cursor={{ stroke: dark ? '#3a3d42' : '#d1d5db', strokeWidth: 1 }}
          contentStyle={{
            background: tooltipBg,
            border: `1px solid ${tooltipBorder}`,
            borderRadius: 8,
            fontSize: 12,
            color: tooltipText,
          }}
          labelStyle={{ color: tick }}
        />
        <Area
          type="monotone"
          dataKey="count"
          name="сводок"
          stroke="#5E6AD2"
          strokeWidth={2}
          fill="url(#fillReports)"
        />
      </AreaChart>
    </ResponsiveContainer>
  )
}
