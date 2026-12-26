export const BUILTIN_LOCALES = ["zh", "en", "ja", "es", "fr", "de", "ru", "pt"] as const;
export type BuiltinLocale = (typeof BUILTIN_LOCALES)[number];

const PRODUCT: Record<BuiltinLocale, Record<string, string>> = {
  zh: {
    send: "发送",
    queue: "排队",
    steer: "插话",
    resumeQueue: "继续队列",
    shortcuts: "快捷键",
    settings: "设置",
    connected: "已连接",
    disconnected: "未连接",
  },
  en: {
    send: "Send",
    queue: "Queue",
    steer: "Steer",
    resumeQueue: "Resume queue",
    shortcuts: "Shortcuts",
    settings: "Settings",
    connected: "Connected",
    disconnected: "Disconnected",
  },
  ja: {
    send: "送信",
    queue: "キュー",
    steer: "割込み",
    resumeQueue: "キューを再開",
    shortcuts: "ショートカット",
    settings: "設定",
    connected: "接続済み",
    disconnected: "未接続",
  },
  es: {
    send: "Enviar",
    queue: "Cola",
    steer: "Interrumpir",
    resumeQueue: "Reanudar cola",
    shortcuts: "Atajos",
    settings: "Ajustes",
    connected: "Conectado",
    disconnected: "Desconectado",
  },
  fr: {
    send: "Envoyer",
    queue: "File",
    steer: "Interrompre",
    resumeQueue: "Reprendre la file",
    shortcuts: "Raccourcis",
    settings: "Paramètres",
    connected: "Connecté",
    disconnected: "Déconnecté",
  },
  de: {
    send: "Senden",
    queue: "Warteschlange",
    steer: "Einschub",
    resumeQueue: "Warteschlange fortsetzen",
    shortcuts: "Tastenkürzel",
    settings: "Einstellungen",
    connected: "Verbunden",
    disconnected: "Getrennt",
  },
  ru: {
    send: "Отправить",
    queue: "Очередь",
    steer: "Вставка",
    resumeQueue: "Продолжить очередь",
    shortcuts: "Сочетания клавиш",
    settings: "Настройки",
    connected: "Подключено",
    disconnected: "Нет соединения",
  },
  pt: {
    send: "Enviar",
    queue: "Fila",
    steer: "Interromper",
    resumeQueue: "Retomar fila",
    shortcuts: "Atalhos",
    settings: "Definições",
    connected: "Ligado",
    disconnected: "Desligado",
  },
};

export function canonicalLocale(requested: string | null | undefined): BuiltinLocale {
  if (requested == null || requested === "") return "en";
  const lower = requested.toLowerCase().replace("_", "-");
  if (lower.startsWith("pt")) return "pt";
  const primary = lower.split("-")[0] ?? "en";
  return (BUILTIN_LOCALES as readonly string[]).includes(primary)
    ? (primary as BuiltinLocale)
    : "en";
}

export function localeFromBrowser(languages: readonly string[] = []): BuiltinLocale {
  for (const item of languages) {
    const matched = canonicalLocale(item);
    if (item.toLowerCase().startsWith(matched)) return matched;
  }
  return "en";
}

export function t(locale: BuiltinLocale, key: string): string {
  return PRODUCT[locale][key] ?? PRODUCT.en[key] ?? key;
}
