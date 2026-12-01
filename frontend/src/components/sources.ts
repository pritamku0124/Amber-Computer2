// Human-readable names for evidence source types.
const SOURCE_LABEL: Record<string, string> = {
  manufacturer_datasheet: 'Datasheet',
  manufacturer_website: 'Manufacturer site',
  certification: 'Certificate',
  gem: 'GeM',
  supplier_website: 'Supplier site',
  supplier_quotation: 'Quotation',
  catalogue: 'Catalogue',
  web_search: 'Web search',
  user_input: 'User input',
  sample_data: 'Sample data',
}

export function sourceLabel(type: string) {
  return SOURCE_LABEL[type] ?? type
}
