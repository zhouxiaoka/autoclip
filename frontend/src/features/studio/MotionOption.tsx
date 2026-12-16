import { t } from '../../i18n'

export default function MotionOption({ value, onChange, disabled }: {
  value?: boolean | null
  onChange: (value: boolean) => void
  disabled?: boolean
}) {
  return (
    <label className="studio-field" style={{ cursor: disabled ? 'default' : 'pointer' }}>
      <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <input type="checkbox" checked={value === true} disabled={disabled}
          onChange={event => onChange(event.currentTarget.checked)} />
        {t('settings.labs.automotion.title')} · 9:16
      </span>
      <small>{t('motion.beta.hint')}</small>
    </label>
  )
}
