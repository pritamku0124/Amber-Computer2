/** Join class names, skipping empty / false values: cx('a', cond && 'b') */
export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(' ')
}
