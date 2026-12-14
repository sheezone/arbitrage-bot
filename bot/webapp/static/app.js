(() => {
  "use strict";

  const tg = window.Telegram && window.Telegram.WebApp;
  if (tg) {
    tg.ready();
    tg.expand();
    applyThemeVars();
    tg.onEvent("themeChanged", applyThemeVars);
    try {
      tg.setHeaderColor("#0b0614");
      tg.setBackgroundColor("#0b0614");
    } catch (e) {
      // older client without these methods -- fine, just skip
    }
  }

  // Splash stays up at least this long so it never flashes-and-vanishes on a fast
  // connection -- feels intentional/branded rather than like a loading glitch.
  const SPLASH_MIN_MS = 550;
  const splashShownAt = Date.now();
  // Official СБП logo mark (owner 2026-12-06), paths from Wikimedia "Faster Payment System Russia logo.svg"
  const SBP_ICON = `<svg class="sbp-ic" viewBox="0 0 97.3 120" width="15" height="18" aria-hidden="true"><path d="M0 26.12l14.532 25.975v15.844L.017 93.863 0 26.12z" fill="#5B57A2"/><path d="M55.797 42.643l13.617-8.346 27.868-.026-41.485 25.414V42.643z" fill="#D90751"/><path d="M55.72 25.967l.077 34.39-14.566-8.95V0l14.49 25.967z" fill="#FAB718"/><path d="M97.282 34.271l-27.869.026-13.693-8.33L41.231 0l56.05 34.271z" fill="#ED6F26"/><path d="M55.797 94.007V77.322l-14.566-8.78.008 51.458 14.558-25.993z" fill="#63B22F"/><path d="M69.38 85.737L14.531 52.095 0 26.12l97.223 59.583-27.844.034z" fill="#1487C9"/><path d="M41.24 120l14.556-25.993 13.583-8.27 27.843-.034L41.24 120z" fill="#017F36"/><path d="M.017 93.863l41.333-25.32-13.896-8.526-12.922 7.922L.017 93.863z" fill="#984995"/></svg>`;
  function hideSplash() {
    const el = document.getElementById("splash");
    if (!el) return;
    const wait = Math.max(0, SPLASH_MIN_MS - (Date.now() - splashShownAt));
    setTimeout(() => el.classList.add("hide"), wait);
  }

  function applyThemeVars() {
    const tp = tg.themeParams || {};
    const root = document.documentElement.style;
    const map = {
      bg_color: "--tg-theme-bg-color",
      secondary_bg_color: "--tg-theme-secondary-bg-color",
      text_color: "--tg-theme-text-color",
      hint_color: "--tg-theme-hint-color",
      link_color: "--tg-theme-link-color",
      button_color: "--tg-theme-button-color",
      button_text_color: "--tg-theme-button-text-color",
    };
    for (const [key, cssVar] of Object.entries(map)) {
      if (tp[key]) root.setProperty(cssVar, tp[key]);
    }
  }

  async function api(path, options) {
    // Read tg.initData fresh on every call rather than once at script load -- some
    // clients populate it a beat after telegram-web-app.js first runs, so a value
    // captured too early could stay empty for the rest of the page's life.
    const initData = tg ? tg.initData : "";
    if (!initData) {
      // Deeper diagnostic than just "empty" -- confirmed both Desktop and mobile fail
      // the same way, so the next question is whether Telegram is putting tgWebAppData
      // in the URL AT ALL (hash/search below) or unsafeInitData has anything either
      // (unsigned, never used for auth, but tells us if Telegram sent *something*).
      const unsafeUser = tg && tg.initDataUnsafe && tg.initDataUnsafe.user;
      const hashParams = new URLSearchParams(location.hash.slice(1));
      const rawTgWebAppData = hashParams.get("tgWebAppData");
      throw new Error(
        `Нет initData (tg=${tg ? "есть" : "нет"}, version=${tg ? tg.version : "?"}, ` +
          `unsafeUser=${unsafeUser ? "id=" + unsafeUser.id : "нет"}, hash_len=${location.hash.length}, ` +
          `tgWebAppData_present=${rawTgWebAppData !== null}, tgWebAppData_len=${
            rawTgWebAppData ? rawTgWebAppData.length : 0
          }, hash_keys=${Array.from(hashParams.keys()).join(",")})`
      );
    }
    const resp = await fetch(path, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        Authorization: "tma " + initData,
        ...(options && options.headers),
      },
    });
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      const err = new Error(body.detail || `HTTP ${resp.status}`);
      err.status = resp.status;
      throw err;
    }
    return resp.json();
  }

  const content = document.getElementById("content");
  const toastEl = document.getElementById("toast");
  const refreshBtn = document.getElementById("refresh-btn");
  const langBtn = document.getElementById("lang-btn");
  const langMenu = document.getElementById("lang-menu");
  const calcBtn = document.getElementById("calc-btn");
  const calcModal = document.getElementById("calc-modal");
  const calcBody = document.getElementById("calc-body");
  const analysisModal = document.getElementById("analysis-modal");
  const analysisBody = document.getElementById("analysis-body");
  const topbarTitleEl = document.getElementById("topbar-title");

  function toast(msg) {
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    setTimeout(() => toastEl.classList.remove("show"), 2200);
  }

  let currentTab = "vilki";
  const SWIPE_TABS_OFF = true;
  let swipeActive = false; // true while a horizontal tab-swipe owns the gesture
  let meCache = null;
  let bookmakersCache = null;
  let refreshTimer = null;

  const HIGH_PROFIT_THRESHOLD = 10;
  const BANKROLL_PRESETS = [500, 1000, 5000, 10000];

  // ---------- i18n ----------
  // Frontend chrome only (labels/buttons/messages) -- backend error strings (e.g. HTTP
  // exception details from api.py) stay Russian regardless, that's a separate, much
  // bigger scope the user didn't ask for. Tajik strings are a best-effort translation,
  // not reviewed by a native speaker -- flag any that read oddly and they can be fixed.
  const I18N = {
    ru: {
      hi: "Привет",
      tab_vilki: "Вилки",
      tab_news: "Новости",
      tab_settings: "Настройки",
      tab_stats: "Статистика",
      tab_sub: "Подписка",
      sub_title: "MAX-доступ",
      sub_admin: "♾️ Безлимитный доступ (админ)",
      sub_trial: "⏳ Пробный период · осталось дней: ",
      sub_active: "💳 Подписка активна · осталось дней: ",
      sub_expired: "Доступ истёк — оформите подписку",
      sub_days: " дн.",
      sub_choose: "Выберите тариф и способ оплаты",
      pay_btn: "💳 Оплатить",
      pay_stars: "⭐ Stars",
      pay_card: "💳 Картой",
      pay_sbp: "СБП",
      pay_waiting: "Ожидаем оплату… подписка продлится автоматически",
      pay_done: "✅ Оплата получена, подписка продлена!",
      pay_failed: "Оплата не прошла",
      pay_no_methods: "Способы оплаты пока не подключены.",
      sub_ref_balance: "Бонус за рефералов (скидка): ",
      tab_admin: "Админ",
      topbar_title: "🔍 Арбитражный бот",
      refresh_btn: "Обновить",
      share_btn: "Поделиться",
      shared: "Вилка отправлена",
      filter_min_profit: "Мин. %",
      filter_all_sports: "Все виды спорта",
      gate_title: "🔒 Доступ ограничен",
      gate_text: "Чтобы пользоваться ботом и мини-приложением, подпишитесь на канал",
      gate_subscribe: "📢 Подписаться",
      gate_check: "✅ Проверить подписку",
      gate_not_yet: "Вы ещё не подписались",
      data_at: "Данные на ",
      msk: " МСК",
      no_vilki: "Сейчас подходящих вилок нет.",
      check_later: "Загляните чуть позже.",
      daily_limit_hit: "🔒 Бесплатный дневной лимит исчерпан. Оформите подписку в боте (Мой профиль → Подписка) для вилок без ограничений.",
      found_vilki: "Найдено вилок: ",
      disclaimer: "18+. Информационно-аналитический сервис сравнения коэффициентов лицензированных БК. Не букмекер, ставки не принимает, доход не гарантирует. Не является призывом к участию в азартных играх.",
      profit: "Расчётная разница: ",
      possible_win: "Расчётный результат: ",
      odds_warning: "Расчёт по текущим коэффициентам, не гарантия дохода. Котировки могут измениться, БК может не принять ставку. 18+.",
      copied: "Скопировано: ",
      copy_failed: "Не удалось скопировать",
      no_h2h: "Личных встреч в базе не нашлось.",
      h2h_title: "Личные встречи (последние ",
      h2h_total: "всего встреч: ",
      draws_label: "Ничьи",
      recent_meeting_events: "Последняя встреча — что произошло",
      form_title: "📈 Форма команд (последние матчи)",
      form_none: "Данных по форме нет.",
      implied_title: "Оценка шансов",
      implied_note: "по коэффициентам букмекеров — не прогноз",
      standing_label: "в таблице",
      pts_short: "очк.",
      goals_short: "мячи",
      tab_calc: "Калькулятор",
      calc_intro: "Расчёт распределения ставки на два исхода по коэффициентам двух БК. Ставки вы делаете сами; это не гарантия дохода.",
      calc_bankroll: "Банкролл (сумма на ставку)",
      calc_odds_a: "Коэффициент, исход 1",
      calc_odds_b: "Коэффициент, исход 2",
      calc_run: "Рассчитать",
      calc_is_arb: "✅ Это вилка",
      calc_not_arb: "⚠️ Не вилка — при таких коэффициентах убыток",
      calc_margin: "Расчётная разница",
      calc_stake_on: "Ставка на исход",
      calc_payout: "Возврат при любом исходе",
      calc_err_odds: "Коэффициенты должны быть больше 1",
            an_title: "Анализ матча",
      sort_pct: "% ↓",
      sort_time: "⏱ раньше",
      copy_all: "Копировать",
      copied_all: "Скопировано ✅",
      age_now: "обновлено {n} сек назад",
      age_min: "обновлено {n} мин назад",
      hint_swipe: "Листайте вкладки свайпом влево-вправо. 🧮 вверху — калькулятор.",
      hint_ok: "Понятно",
      hist_recent: "Недавние — могли измениться",
      hist_seen: "видели {n} назад",
      u_sec: "сек", u_min: "мин", u_hr: "ч",
an_news: "Новости (травмы, форма, дисквалификации)",
      an_lineups: "Составы и расстановка",
      an_lineups_none: "Составы станут известны ближе к началу матча. Структурные составы/травмы доступны только на платном источнике данных.",
      loading: "Загрузка…",
      daily_limit_reached: "Лимит на сегодня исчерпан",
      analyze_btn: "🔍 Проанализировать",
      view_analysis: "📊 Посмотреть анализ",
      error_prefix: "Ошибка: ",
      no_fresh_news: "За последние 24 часа свежих новостей не нашлось.",
      no_news_data: "Пока нет данных для новостной сводки.",
      news_meta_line:
        "Новости по популярным матчам — только факты (заголовки), без прогнозов. «Проанализировать» добавляет форму команд, личные встречи и оценку шансов по коэффициентам БК — 1 раз в день.",
      bankroll: "Банкролл",
      profit_threshold: "Порог прибыли",
      profit_threshold_label: "Минимальный % прибыли для показа вилки",
      profit_threshold_hint: "Можно указать дробное значение, например 0.6",
      period: "Период",
      horizon_24: "До 24 часов",
      horizon_more24: "Более 24 часов",
      my_bookmakers: "Мои букмекеры",
      notifications: "Уведомления",
      muted_label: "🔕 Тихий режим (без звука)",
      save: "Сохранить",
      err_bankroll_positive: "Банкролл должен быть больше 0",
      err_threshold_negative: "Порог прибыли не может быть отрицательным",
      err_need_horizon: "Нужно оставить хотя бы один период",
      err_need_bookmaker: "Нужно оставить хотя бы одного букмекера",
      settings_saved: "Настройки сохранены ✅",
      save_failed: "Не удалось сохранить: ",
      today: "Сегодня",
      stat_found_vilki: "Найдено вилок",
      stat_avg_profit: "Средняя прибыль",
      stat_best_profit: "Лучшая прибыль",
      all_time: "За всё время",
      admin_users: "Пользователи",
      admin_total: "Всего",
      admin_on_trial: "На пробном",
      admin_has_access: "С доступом",
      admin_expired: "Доступ истёк",
      admin_notifications_on: "Уведомления вкл",
      admin_referred: "По рефералке",
      admin_payments: "Оплаты",
      admin_units: " шт · ",
      admin_no_payments: "Платежей ещё не было.",
      admin_sources: "Источники регистраций",
      admin_organic: "органика / без метки",
      admin_no_data: "Нет данных.",
      admin_recent_users: "Последние пользователи",
      admin_no_users: "Пользователей ещё нет.",
    },
    tg: {
      hi: "Салом",
      tab_vilki: "Арбитраж",
      tab_news: "Хабарҳо",
      tab_settings: "Танзимот",
      tab_stats: "Омор",
      tab_sub: "Обуна",
      sub_title: "Обуна",
      sub_admin: "♾️ Дастрасии беохир (админ)",
      sub_trial: "⏳ Давраи озмоишӣ · рӯзҳои боқимонда: ",
      sub_active: "💳 Обуна фаъол · рӯзҳои боқимонда: ",
      sub_expired: "Дастрасӣ тамом шуд — обуна харед",
      sub_days: " рӯз",
      sub_choose: "Тариф ва усули пардохтро интихоб кунед",
      pay_btn: "💳 Пардохт",
      pay_stars: "⭐ Stars",
      pay_card: "💳 Корт",
      pay_sbp: "СБП",
      pay_waiting: "Интизори пардохт… обуна худкор дароз мешавад",
      pay_done: "✅ Пардохт қабул шуд, обуна дароз шуд!",
      pay_failed: "Пардохт анҷом наёфт",
      pay_no_methods: "Усулҳои пардохт ҳоло пайваст нестанд.",
      sub_ref_balance: "Бонуси рефералӣ (тахфиф): ",
      tab_admin: "Админ",
      topbar_title: "🔍 Боти арбитражӣ",
      refresh_btn: "Навсозӣ",
      share_btn: "Мубодила",
      shared: "Вилка фиристода шуд",
      filter_min_profit: "Ҳадди %",
      filter_all_sports: "Ҳамаи намудҳои варзиш",
      gate_title: "🔒 Дастрасӣ маҳдуд аст",
      gate_text: "Барои истифодаи бот ва мини-барнома ба канал обуна шавед",
      gate_subscribe: "📢 Обуна шудан",
      gate_check: "✅ Санҷидани обуна",
      gate_not_yet: "Шумо ҳанӯз обуна нашудаед",
      data_at: "Маълумот аз соати ",
      msk: " МСК",
      no_vilki: "Ҳоло вилкаҳои мувофиқ нест.",
      check_later: "Баъд аз каме вақт дубора нигаред.",
      daily_limit_hit: "🔒 Ҳадди ройгони рӯзона тамом шуд. Дар бот обуна харед (Профили ман → Обуна) барои вилкаҳои беохир.",
      found_vilki: "Вилкаҳои ёфтшуда: ",
      disclaimer: "18+. Хидмати иттилоотӣ-таҳлилии муқоисаи коэффисиентҳои БК-и иҷозатдор. Букмекер нест, ставка қабул намекунад, даромадро кафолат намедиҳад. Даъват ба бозии қиморӣ нест.",
      profit: "Фарқи ҳисобӣ: ",
      possible_win: "Натиҷаи ҳисобӣ: ",
      odds_warning: "Ҳисоб аз рӯи коэффисиентҳои ҷорӣ, кафолати даромад нест. Котировкаҳо тағйир ёфта метавонанд. 18+.",
      copied: "Нусхабардорӣ шуд: ",
      copy_failed: "Нусхабардорӣ ба амал наомад",
      no_h2h: "Дар пойгоҳи додаҳо вохӯриҳои шахсӣ ёфт нашуданд.",
      h2h_title: "Вохӯриҳои шахсӣ (охирин ",
      h2h_total: "ҳамагӣ вохӯриҳо: ",
      draws_label: "Баробарӣ",
      recent_meeting_events: "Вохӯрии охирин — чӣ рӯй дод",
      form_title: "📈 Шакли дастаҳо (бозиҳои охирин)",
      form_none: "Маълумоти шакл нест.",
      implied_title: "Арзёбии шансҳо",
      implied_note: "аз рӯи коэффисиентҳои букмекерҳо — на пешгӯӣ",
      standing_label: "дар ҷадвал",
      pts_short: "хол",
      goals_short: "тӯбҳо",
      tab_calc: "Ҳисобкунак",
      calc_intro: "Ҳисоби тақсими ставка ба ду натиҷа аз рӯи коэффисиентҳои ду БК. Ставкаро худатон мегузоред; ин кафолати даромад нест.",
      calc_bankroll: "Бонкролл (маблағ барои ставка)",
      calc_odds_a: "Коэффисиент, натиҷаи 1",
      calc_odds_b: "Коэффисиент, натиҷаи 2",
      calc_run: "Ҳисоб кардан",
      calc_is_arb: "✅ Ин вилка аст",
      calc_not_arb: "⚠️ Вилка нест — бо чунин коэффисиентҳо зарар",
      calc_margin: "Фарқи ҳисобӣ",
      calc_stake_on: "Ставка ба натиҷа",
      calc_payout: "Бозгашт дар ҳар натиҷа",
      calc_err_odds: "Коэффисиентҳо бояд аз 1 зиёд бошанд",
            an_title: "Таҳлили бозӣ",
      sort_pct: "% ↓",
      sort_time: "⏱ пештар",
      copy_all: "Нусха",
      copied_all: "Нусхабардорӣ шуд ✅",
      age_now: "{n} сон пеш нав шуд",
      age_min: "{n} дақ пеш нав шуд",
      hint_swipe: "Бахшҳоро бо свайп чап-рост варақ занед. 🧮 боло — ҳисобкунак.",
      hint_ok: "Фаҳмидам",
      hist_recent: "Наздикӣ — метавонанд тағйир ёбанд",
      hist_seen: "{n} пеш дида шуд",
      u_sec: "сон", u_min: "дақ", u_hr: "соат",
an_news: "Хабарҳо (ҷароҳатҳо, шакл, дисквалификатсия)",
      an_lineups: "Ҳайат ва ҷобаҷогузорӣ",
      an_lineups_none: "Ҳайатҳо наздик ба оғози бозӣ маълум мешаванд. Ҳайат/ҷароҳатҳои сохторӣ танҳо дар манбаи пулакӣ дастрасанд.",
      loading: "Боргирӣ…",
      daily_limit_reached: "Лимити имрӯза тамом шуд",
      analyze_btn: "🔍 Таҳлил кардан",
      view_analysis: "📊 Дидани таҳлил",
      error_prefix: "Хато: ",
      no_fresh_news: "Дар 24 соати охир хабарҳои нав ёфт нашуданд.",
      no_news_data: "Ҳоло барои хулосаи хабарҳо маълумот нест.",
      news_meta_line:
        "Хабарҳо оид ба бозиҳои маъмул — танҳо далелҳо (сарлавҳаҳо), бидуни пешгӯӣ. «Таҳлил» шакли дастаҳо, вохӯриҳои шахсӣ ва арзёбии шансро аз рӯи коэффисиентҳо илова мекунад — 1 бор дар рӯз.",
      bankroll: "Бонкролл",
      profit_threshold: "Ҳадди фоида",
      profit_threshold_label: "Фоизи ҳадди ақали фоида барои нишон додани вилка",
      profit_threshold_hint: "Метавонед қимати касрӣ нависед, масалан 0.6",
      period: "Давра",
      horizon_24: "То 24 соат",
      horizon_more24: "Зиёда аз 24 соат",
      my_bookmakers: "Букмекерҳои ман",
      notifications: "Огоҳиномаҳо",
      muted_label: "🔕 Реҷаи ором (бе садо)",
      save: "Нигоҳ доштан",
      err_bankroll_positive: "Бонкролл бояд аз 0 зиёд бошад",
      err_threshold_negative: "Ҳадди фоида наметавонад манфӣ бошад",
      err_need_horizon: "Бояд ҳадди ақал як давра боқӣ монад",
      err_need_bookmaker: "Бояд ҳадди ақал як букмекер боқӣ монад",
      settings_saved: "Танзимот нигоҳ дошта шуд ✅",
      save_failed: "Нигоҳ доштан ноком шуд: ",
      today: "Имрӯз",
      stat_found_vilki: "Вилкаҳои ёфтшуда",
      stat_avg_profit: "Фоидаи миёна",
      stat_best_profit: "Беҳтарин фоида",
      all_time: "Дар тамоми давра",
      admin_users: "Корбарон",
      admin_total: "Ҳамагӣ",
      admin_on_trial: "Дар озмоишӣ",
      admin_has_access: "Бо дастрасӣ",
      admin_expired: "Дастрасӣ тамом шуд",
      admin_notifications_on: "Огоҳиномаҳо фаъол",
      admin_referred: "Тавассути реферал",
      admin_payments: "Пардохтҳо",
      admin_units: " адад · ",
      admin_no_payments: "Пардохт ҳанӯз набудааст.",
      admin_sources: "Манбаъҳои сабтном",
      admin_organic: "органикӣ / бе тег",
      admin_no_data: "Маълумот нест.",
      admin_recent_users: "Корбарони охирин",
      admin_no_users: "Корбарон ҳанӯз нест.",
    },
    en: {
      hi: "Hi",
      tab_vilki: "Arbs",
      tab_news: "News",
      tab_settings: "Settings",
      tab_stats: "Stats",
      tab_sub: "Subscription",
      sub_title: "Subscription",
      sub_admin: "♾️ Unlimited access (admin)",
      sub_trial: "⏳ Trial · days left: ",
      sub_active: "💳 Subscription active · days left: ",
      sub_expired: "Access expired — subscribe to continue",
      sub_days: " days",
      sub_choose: "Choose a plan and payment method",
      pay_btn: "💳 Pay",
      pay_stars: "⭐ Stars",
      pay_card: "💳 Card",
      pay_sbp: "SBP",
      pay_waiting: "Waiting for payment… your subscription will extend automatically",
      pay_done: "✅ Payment received, subscription extended!",
      pay_failed: "Payment failed",
      pay_no_methods: "No payment methods are connected yet.",
      sub_ref_balance: "Referral bonus (discount): ",
      tab_admin: "Admin",
      topbar_title: "🔍 Arbitrage bot",
      refresh_btn: "Refresh",
      share_btn: "Share",
      shared: "Arb shared",
      filter_min_profit: "Min %",
      filter_all_sports: "All sports",
      gate_title: "🔒 Access restricted",
      gate_text: "To use the bot and the mini app, subscribe to the channel",
      gate_subscribe: "📢 Subscribe",
      gate_check: "✅ Check subscription",
      gate_not_yet: "You haven't subscribed yet",
      data_at: "Data as of ",
      msk: " MSK",
      no_vilki: "No suitable arbs right now.",
      check_later: "Check back a little later.",
      daily_limit_hit: "🔒 Free daily limit reached. Subscribe in the bot (My Profile → Subscription) for unlimited arbs.",
      found_vilki: "Arbs found: ",
      disclaimer: "18+. An information and analytics service comparing licensed bookmakers' odds. Not a bookmaker, takes no bets, guarantees no income. Not a call to gamble.",
      profit: "Calc. margin: ",
      possible_win: "Calc. result: ",
      odds_warning: "A model figure at current odds, not guaranteed income. Odds may move, the bookmaker may refuse the bet. 18+.",
      copied: "Copied: ",
      copy_failed: "Couldn't copy",
      no_h2h: "No head-to-head meetings in the database.",
      h2h_title: "Head-to-head (last ",
      h2h_total: "total meetings: ",
      draws_label: "Draws",
      recent_meeting_events: "Last meeting — what happened",
      form_title: "📈 Team form (recent matches)",
      form_none: "No form data.",
      implied_title: "Chance estimate",
      implied_note: "from bookmaker odds — not a prediction",
      standing_label: "in the table",
      pts_short: "pts",
      goals_short: "goals",
      tab_calc: "Calculator",
      calc_intro: "Splits a stake across two outcomes by two bookmakers' odds. You place the bets yourself; this is not guaranteed income.",
      calc_bankroll: "Bankroll (total stake)",
      calc_odds_a: "Odds, outcome 1",
      calc_odds_b: "Odds, outcome 2",
      calc_run: "Calculate",
      calc_is_arb: "✅ It's an arb",
      calc_not_arb: "⚠️ Not an arb — a loss at these odds",
      calc_margin: "Calc. margin",
      calc_stake_on: "Stake on outcome",
      calc_payout: "Return on either outcome",
      calc_err_odds: "Odds must be greater than 1",
            an_title: "Match analysis",
      sort_pct: "% ↓",
      sort_time: "⏱ sooner",
      copy_all: "Copy",
      copied_all: "Copied ✅",
      age_now: "updated {n}s ago",
      age_min: "updated {n}m ago",
      hint_swipe: "Swipe left/right to change tabs. 🧮 up top is the calculator.",
      hint_ok: "Got it",
      hist_recent: "Recent — may have changed",
      hist_seen: "seen {n} ago",
      u_sec: "s", u_min: "m", u_hr: "h",
an_news: "News (injuries, form, suspensions)",
      an_lineups: "Lineups & formation",
      an_lineups_none: "Lineups appear closer to kickoff. Structured lineups/injuries are only available on a paid data source.",
      loading: "Loading…",
      daily_limit_reached: "Today's limit reached",
      analyze_btn: "🔍 Analyze",
      view_analysis: "📊 View analysis",
      error_prefix: "Error: ",
      no_fresh_news: "No fresh news in the last 24 hours.",
      no_news_data: "No data for the news digest yet.",
      news_meta_line:
        "News on popular matches — facts only (headlines), no predictions. \"Analyze\" adds team form, head-to-head and an odds-implied chance estimate — once a day.",
      bankroll: "Bankroll",
      profit_threshold: "Profit threshold",
      profit_threshold_label: "Minimum profit % for an arb to be shown",
      profit_threshold_hint: "A fractional value is allowed, e.g. 0.6",
      period: "Period",
      horizon_24: "Within 24 hours",
      horizon_more24: "More than 24 hours",
      my_bookmakers: "My bookmakers",
      notifications: "Notifications",
      muted_label: "🔕 Silent mode (no sound)",
      save: "Save",
      err_bankroll_positive: "Bankroll must be greater than 0",
      err_threshold_negative: "Profit threshold can't be negative",
      err_need_horizon: "Keep at least one period",
      err_need_bookmaker: "Keep at least one bookmaker",
      settings_saved: "Settings saved ✅",
      save_failed: "Couldn't save: ",
      today: "Today",
      stat_found_vilki: "Arbs found",
      stat_avg_profit: "Average profit",
      stat_best_profit: "Best profit",
      all_time: "All time",
      admin_users: "Users",
      admin_total: "Total",
      admin_on_trial: "On trial",
      admin_has_access: "With access",
      admin_expired: "Access expired",
      admin_notifications_on: "Notifications on",
      admin_referred: "Via referral",
      admin_payments: "Payments",
      admin_units: " pcs · ",
      admin_no_payments: "No payments yet.",
      admin_sources: "Signup sources",
      admin_organic: "organic / untagged",
      admin_no_data: "No data.",
      admin_recent_users: "Recent users",
      admin_no_users: "No users yet.",
    },
  };

  const SUPPORTED_LANGS = ["ru", "en", "tg"];
  let currentLang = "ru";
  try {
    const stored = localStorage.getItem("lang");
    if (SUPPORTED_LANGS.includes(stored)) currentLang = stored;
  } catch (e) {
    // localStorage can throw (private mode, blocked site data) -- ru default is fine.
  }

  function t(key) {
    return (I18N[currentLang] && I18N[currentLang][key]) || I18N.ru[key] || key;
  }

  const TIME_HORIZON_LABELS = () => ({ 1: t("horizon_24"), 2: t("horizon_more24") });

  function applyStaticLabels() {
    topbarTitleEl.textContent = t("topbar_title");
    document.querySelector('[data-tab="vilki"]').textContent = t("tab_vilki");
    document.querySelector('[data-tab="news"]').textContent = t("tab_news");
    document.querySelector('[data-tab="settings"]').textContent = t("tab_settings");
    document.getElementById("stats-modal-title").textContent = t("tab_stats");
    document.querySelector('[data-tab="sub"]').textContent = t("tab_sub");
    calcBtn.title = t("tab_calc");
    document.getElementById("calc-modal-title").textContent = t("tab_calc");
    document.getElementById("analysis-modal-title").textContent = t("an_title");
    document.getElementById("admin-tab").textContent = t("tab_admin");
    document.querySelectorAll(".lang-menu-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.lang === currentLang);
    });
    applyMainButtonLabel();
  }
  applyStaticLabels();

  function closeLangMenu() {
    langMenu.hidden = true;
  }

  langBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    haptic("light");
    langMenu.hidden = !langMenu.hidden;
  });

  langMenu.querySelectorAll(".lang-menu-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const chosen = SUPPORTED_LANGS.includes(btn.dataset.lang) ? btn.dataset.lang : "ru";
      closeLangMenu();
      if (chosen === currentLang) return;
      haptic("light");
      currentLang = chosen;
      try {
        localStorage.setItem("lang", currentLang);
      } catch (e) {
        // Per-viewer convenience only -- fine if it doesn't persist.
      }
      applyStaticLabels();
      switchTab(currentTab);
      api("/api/settings", { method: "POST", body: JSON.stringify({ language: currentLang }) }).catch(() => {});
    });
  });

  document.addEventListener("click", (e) => {
    if (!langMenu.hidden && !langMenu.contains(e.target) && e.target !== langBtn) closeLangMenu();
  });

  function haptic(style) {
    if (tg && tg.HapticFeedback) tg.HapticFeedback.impactOccurred(style || "light");
  }
  function hapticNotify(type) {
    if (tg && tg.HapticFeedback) tg.HapticFeedback.notificationOccurred(type);
  }
  // Vibration patterns (owner 2026-12-11 «больше вибраций интересных»): sequences of
  // Telegram impacts. Each step is [delayMs, style]; style "ok"/"err"/"sel" are the
  // notification / selection kinds.
  const HAPTIC_PATTERNS = {
    reveal: [[0, "light"], [140, "light"], [110, "medium"], [90, "medium"], [70, "rigid"], [160, "heavy"], [120, "ok"]],
    heartbeat: [[0, "soft"], [130, "medium"]],
    cascade: [],
    pay: [[0, "heavy"], [120, "medium"], [90, "light"], [90, "light"], [140, "ok"]],
    unlock: [[0, "rigid"], [80, "heavy"]],
    open: [[0, "soft"]],
    sel: [[0, "sel"]],
  };
  function hapticPattern(name, n) {
    if (!(tg && tg.HapticFeedback)) return;
    const steps = name === "cascade" ? Array.from({ length: Math.min(n || 5, 10) }, (_, i) => [i ? 85 : 0, i === (n || 5) - 1 ? "medium" : "soft"]) : HAPTIC_PATTERNS[name];
    if (!steps) return;
    let at = 0;
    for (const [d, s] of steps) {
      at += d;
      setTimeout(() => {
        try {
          if (s === "ok") tg.HapticFeedback.notificationOccurred("success");
          else if (s === "err") tg.HapticFeedback.notificationOccurred("error");
          else if (s === "sel") tg.HapticFeedback.selectionChanged();
          else tg.HapticFeedback.impactOccurred(s);
        } catch (e) { /* old client */ }
      }, at);
    }
  }
  // folds (details) give a soft tap; premium buttons a firm one
  document.addEventListener("toggle", (e) => { if (e.target.tagName === "DETAILS" && e.target.open) hapticPattern("open"); }, true);
  document.addEventListener("pointerdown", (e) => { if (e.target.closest && e.target.closest(".pro-buy, .lock-banner, .an-locked")) hapticPattern("unlock"); }, true);

  // Shaped skeletons that echo the real layout so content doesn't jump when it loads.
  const skVilka = `<div class="sk-vilka">
      <div class="skeleton sk-line w40"></div>
      <div class="skeleton sk-line w75"></div>
      <div class="skeleton sk-pill"></div>
      <div class="skeleton sk-block"></div>
    </div>`;
  const skeletons = {
    sub: `<div class="skeleton skeleton-card"></div><div class="skeleton skeleton-card"></div>`,
    vilki: skVilka.repeat(3),
    news: skVilka.repeat(2),
    settings: `<div class="skeleton sk-block" style="height:120px;margin-bottom:12px"></div>`.repeat(3),
    stats: `<div class="stat-grid"><div class="skeleton skeleton-stat"></div><div class="skeleton skeleton-stat"></div></div>`,
    admin: `<div class="skeleton sk-block" style="height:120px;margin-bottom:12px"></div>`.repeat(2),
  };

  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.tab === currentTab) return;
      haptic("light");
      const tabs = visibleTabs();
      const from = tabs.findIndex((b) => b.dataset.tab === currentTab);
      const to = tabs.findIndex((b) => b.dataset.tab === btn.dataset.tab);
      animatedSwitch(btn.dataset.tab, to > from ? -1 : 1);
    });
  });
  refreshBtn.addEventListener("click", () => {
    haptic("light");
    loadTab(currentTab, true);
  });

  // Back navigation (owner 2026-12-08): swipe left -> right (or Telegram's ‹ Back) returns
  // to the previous screen. Tabs keep a small history; sub-screens with their own
  // «← Назад» button and open modals are closed first.
  const tabHistory = [];
  let navBack = false;
  let navStarted = false; // the very first switchTab (app start) is not a "previous screen"

  function goBack() {
    if (!analysisModal.hidden) { closeAnalysis(); return true; }
    if (!statsModal.hidden) { closeStats(); return true; }
    if (!calcModal.hidden) { closeCalc(); return true; }
    const ovClose = document.querySelector('.onb [data-a="x"]');
    if (ovClose) { ovClose.click(); return true; }
    const subBack = content.querySelector('[id$="-back"]');
    if (subBack) { subBack.click(); window.scrollTo(0, 0); return true; }
    while (tabHistory.length && tabHistory[tabHistory.length - 1] === currentTab) tabHistory.pop();
    const prev = tabHistory.pop() || (currentTab !== "home" ? "home" : null);
    if (!prev) return false;
    navBack = true;
    switchTab(prev);
    window.scrollTo(0, 0);
    return true;
  }

  function syncTgBack() {
    const bb = tg && tg.BackButton;
    if (!bb) return;
    try { currentTab && currentTab !== "home" ? bb.show() : bb.hide(); } catch (e) { /* old client */ }
  }
  try { if (tg && tg.BackButton) tg.BackButton.onClick(() => { haptic("light"); goBack(); }); } catch (e) { /* old client */ }

  (function swipeBack() {
    let sx = 0, sy = 0, st = 0, track = false;
    const arrow = document.createElement("div");
    arrow.className = "swipe-back";
    arrow.textContent = "‹";
    document.body.appendChild(arrow);
    const scrollsX = (el) => {
      for (; el && el !== document.body; el = el.parentElement) {
        if (el.scrollWidth - el.clientWidth > 4 && getComputedStyle(el).overflowX !== "visible") return true;
      }
      return false;
    };
    const hide = () => { arrow.style.opacity = "0"; arrow.style.transform = "translate(-40px,-50%)"; };
    document.addEventListener("touchstart", (e) => {
      track = false;
      if (e.touches.length !== 1) return;
      if (e.target.closest && e.target.closest("input,textarea,select,[contenteditable]")) return;
      if (scrollsX(e.target)) return;
      sx = e.touches[0].clientX; sy = e.touches[0].clientY; st = Date.now(); track = true;
    }, { passive: true });
    document.addEventListener("touchmove", (e) => {
      if (!track) return;
      const dx = e.touches[0].clientX - sx, dy = e.touches[0].clientY - sy;
      if (Math.abs(dy) > 14 && Math.abs(dy) > Math.abs(dx)) { track = false; hide(); return; }
      if (dx <= 0) { hide(); return; }
      const p = Math.min(1, dx / 90);
      arrow.style.opacity = String(p);
      arrow.style.transform = `translate(${-40 + p * 52}px,-50%) scale(${0.7 + p * 0.3})`;
    }, { passive: true });
    document.addEventListener("touchend", (e) => {
      if (!track) return;
      track = false;
      hide();
      const dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
      const flick = Date.now() - st < 280 && dx > 55;
      if ((dx > 90 || flick) && Math.abs(dy) < 70) goBack();
    }, { passive: true });
    document.addEventListener("touchcancel", () => { track = false; hide(); }, { passive: true });
  })();

  function switchTab(tab) {
    if (navStarted && !navBack && currentTab && currentTab !== tab) {
      tabHistory.push(currentTab);
      if (tabHistory.length > 30) tabHistory.shift();
    }
    navBack = false;
    navStarted = true;
    currentTab = tab;
    syncTgBack();
    try {
      localStorage.setItem("last_tab", tab);
    } catch (e) {
      /* per-viewer convenience only */
    }
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    updateScreenHead(tab);
    content.innerHTML = skeletons[tab] || `<div class="skeleton sk-block" style="height:160px;margin-bottom:12px"></div>`.repeat(2);
    loadTab(tab);
  }

  // Slide the current page off in `dir` (-1 = new page enters from the right / moving
  // forward, +1 = from the left), swap content while it's hidden, then ease the new
  // page in. Used by both the swipe gesture and a tab-bar tap so navigation always
  // feels like flipping. Transform + opacity together (partial travel) so the swap in
  // the middle is invisible and the motion stays light rather than a hard full-width
  // slam. One easing curve throughout; double-rAF between the swap and the slide-in so
  // the browser paints the off-screen start before animating from it.
  const SWIPE_EASE = "cubic-bezier(0.22, 1, 0.36, 1)";
  const REDUCE_MOTION = (() => {
    try {
      return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    } catch (e) {
      return false;
    }
  })();
  let animating = false;
  function animatedSwitch(tab, dir) {
    if (REDUCE_MOTION) {
      content.style.transform = "";
      content.style.opacity = "";
      if (tab !== currentTab) switchTab(tab);
      return;
    }
    if (animating || tab === currentTab) {
      if (tab === currentTab) {
        content.style.transition = `transform 0.22s ${SWIPE_EASE}, opacity 0.22s ${SWIPE_EASE}`;
        content.style.transform = "";
        content.style.opacity = "";
      }
      return;
    }
    animating = true;
    const w = content.clientWidth || window.innerWidth;
    const travel = Math.round(w * 0.55);
    content.style.transition = `transform 0.2s ${SWIPE_EASE}, opacity 0.18s linear`;
    content.style.transform = `translateX(${dir * -travel}px)`;
    content.style.opacity = "0";
    let swapped = false;
    const finish = () => {
      if (swapped) return;
      swapped = true;
      content.removeEventListener("transitionend", finish);
      switchTab(tab);
      content.style.transition = "none";
      content.style.transform = `translateX(${dir * travel}px)`;
      content.style.opacity = "0";
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          content.style.transition = `transform 0.28s ${SWIPE_EASE}, opacity 0.22s linear`;
          content.style.transform = "";
          content.style.opacity = "1";
          setTimeout(() => {
            content.style.transition = "";
            content.style.opacity = "";
            animating = false;
          }, 300);
        });
      });
    };
    content.addEventListener("transitionend", finish);
    setTimeout(finish, 230); // fallback if transitionend is missed
  }

  // Order of tabs as swiping should cycle through them -- only the ones actually
  // visible right now (admin-tab stays `hidden` in the DOM for non-admins, so it's
  // naturally excluded without any extra bookkeeping).
  function visibleTabs() {
    return Array.from(document.querySelectorAll(".tab")).filter((b) => !b.hidden);
  }

  // ---------- swipe between tabs ----------
  // The content area follows the finger horizontally (rubber-banding at the first/last
  // tab), and on release either flips to the neighbouring tab or snaps back -- so pages
  // feel paged through, not just tapped. `touch-action: pan-y` on #content keeps the
  // browser owning vertical scroll, so this never has to preventDefault.
  (function setupTabSwipe() {
    let startX = 0, startY = 0, startT = 0, axis = null, dxNow = 0;

    function canScrollXUnder(target) {
      let el = target;
      while (el && el !== content) {
        if (el.scrollWidth - el.clientWidth > 4) return true;
        el = el.parentElement;
      }
      return false;
    }

    content.addEventListener("touchstart", (e) => {
      // No tab swiping in the home + bottom-nav layout: screens open from home cards.
      if (SWIPE_TABS_OFF || e.touches.length !== 1 || animating || !calcModal.hidden || !analysisModal.hidden || !statsModal.hidden) return;
      startX = e.touches[0].clientX;
      startY = e.touches[0].clientY;
      startT = Date.now();
      axis = null;
      dxNow = 0;
    }, { passive: true });

    content.addEventListener("touchmove", (e) => {
      if (startT === 0) return;
      const dx = e.touches[0].clientX - startX;
      const dy = e.touches[0].clientY - startY;
      if (axis === null) {
        if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
        // vertical, or starting inside something that scrolls sideways -> let it be
        if (Math.abs(dy) > Math.abs(dx) || canScrollXUnder(e.target)) {
          axis = "y";
          return;
        }
        axis = "x";
        swipeActive = true;
        content.style.transition = "none";
      }
      if (axis !== "x") return;
      const tabs = visibleTabs();
      const idx = tabs.findIndex((b) => b.dataset.tab === currentTab);
      const w = content.clientWidth || window.innerWidth;
      const atEnd = (dx < 0 && idx >= tabs.length - 1) || (dx > 0 && idx <= 0);
      dxNow = atEnd ? dx * 0.28 : dx; // rubber-band past the ends
      // Slight fade as the page is dragged, so it connects to the release animation.
      content.style.transform = `translateX(${dxNow}px)`;
      content.style.opacity = String(1 - Math.min(0.3, Math.abs(dxNow) / w));
    }, { passive: true });

    function endSwipe() {
      if (startT === 0) return;
      const wasX = axis === "x";
      const dx = dxNow;
      const elapsed = Date.now() - startT;
      startT = 0;
      axis = null;
      swipeActive = false;
      if (!wasX) return;
      const w = content.clientWidth || window.innerWidth;
      const flick = Math.abs(dx) > 45 && elapsed < 250;
      const tabs = visibleTabs();
      const idx = tabs.findIndex((b) => b.dataset.tab === currentTab);
      const dir = dx < 0 ? -1 : 1; // dx<0 -> go to next tab (enters from right)
      const nextIdx = dx < 0 ? idx + 1 : idx - 1;
      if ((Math.abs(dx) > w * 0.25 || flick) && nextIdx >= 0 && nextIdx < tabs.length) {
        haptic("light");
        animatedSwitch(tabs[nextIdx].dataset.tab, dir);
      } else {
        content.style.transition = `transform 0.24s ${SWIPE_EASE}, opacity 0.24s ${SWIPE_EASE}`;
        content.style.transform = "";
        content.style.opacity = "";
        setTimeout(() => (content.style.transition = ""), 260);
      }
    }
    content.addEventListener("touchend", endSwipe, { passive: true });
    content.addEventListener("touchcancel", endSwipe, { passive: true });
  })();

  // ---------- pull-to-refresh ----------
  // No library -- just enough touch math to drag #content down against a rubber-band
  // resistance curve and fire a manual refresh past a threshold. Only engages when the
  // page is already scrolled to the very top, so it never hijacks normal scrolling.
  (function setupPullToRefresh() {
    const indicator = document.getElementById("ptr-indicator");
    const PTR_THRESHOLD = 64;
    let startY = 0, pulling = false, dragged = 0;

    function atTop() {
      return (window.scrollY || document.documentElement.scrollTop || 0) <= 0;
    }

    content.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches.length !== 1 || !atTop()) return;
        startY = e.touches[0].clientY;
        pulling = true;
        dragged = 0;
      },
      { passive: true }
    );
    content.addEventListener(
      "touchmove",
      (e) => {
        if (!pulling || swipeActive) return;
        const dy = e.touches[0].clientY - startY;
        if (dy <= 0) {
          dragged = 0;
          content.style.transform = "";
          indicator.style.opacity = "0";
          return;
        }
        // Resistance curve -- each extra pixel of real drag moves the content less the
        // further it's already pulled, so it never feels like it's chasing the finger.
        dragged = Math.min(90, Math.sqrt(dy) * 6);
        content.style.transform = `translateY(${dragged}px)`;
        indicator.style.opacity = Math.min(1, dragged / PTR_THRESHOLD).toFixed(2);
        indicator.style.transform = `translateX(-50%) rotate(${dragged * 3}deg)`;
      },
      { passive: true }
    );
    content.addEventListener("touchend", () => {
      if (!pulling) return;
      pulling = false;
      content.style.transform = "";
      if (dragged >= PTR_THRESHOLD) {
        haptic("medium");
        indicator.classList.add("spin");
        loadTab(currentTab, true).finally(() => {
          indicator.classList.remove("spin");
          indicator.style.opacity = "0";
        });
      } else {
        indicator.style.opacity = "0";
      }
      dragged = 0;
    });
  })();

  // Telegram MainButton (the big bottom "ОБНОВИТЬ") intentionally NOT used -- the 🔄
  // icon in the topbar covers refresh and the bottom bar just crowded the screen.
  if (tg && tg.MainButton) tg.MainButton.hide();
  function applyMainButtonLabel() {}

  async function loadTab(tab, manual) {
    if (manual) refreshBtn.classList.add("spinning");
    try {
      if (tab === "home") await renderHome();
      else if (tab === "ai") await renderAiMatches();
      else if (tab === "picks") await renderPicks();
      else if (tab === "express") { switchTab("home"); return; }
      else if (tab === "help") renderHelp();
      else if (tab === "aistats") await renderAiStats();
      else if (tab === "vilki") { await renderVilki(); await vilkiRunBanner(); }
      else if (tab === "news") await renderNews();
      else if (tab === "settings") await renderSettings();
      else if (tab === "stats") await renderStats();
      else if (tab === "sub") await renderSub();
      else if (tab === "admin") await renderAdmin();
    } catch (e) {
      // Subscription revoked mid-session (or the gate was just turned on) -- re-check
      // via /api/me rather than just toasting a raw 403, so the gate screen (with its
      // own subscribe/check buttons) takes over instead of leaving a broken tab up.
      if (e.status === 403) {
        try {
          const me = await api("/api/me");
          meCache = me;
          if (me.channel_required && !me.is_subscribed) {
            renderSubscriptionGate(me.channel_username);
            return;
          }
        } catch (e2) {
          // fall through to the generic toast below
        }
      }
      toast(t("error_prefix") + e.message);
    } finally {
      if (manual) refreshBtn.classList.remove("spinning");
    }
  }

  // ---------- Вилки ----------

  // Space-grouped thousands, period decimal (matches format_amount on the bot side) --
  // a bankroll of 1 000 000 (a real preset) otherwise renders as one unbroken digit run.
  function fmtMoney(n) {
    return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).replace(/,/g, " ");
  }

  function fmtMoscowTime(iso) {
    if (!iso) return "";
    try {
      return new Date(iso * 1000).toLocaleTimeString("ru-RU", { timeZone: "Europe/Moscow", hour: "2-digit", minute: "2-digit" });
    } catch (e) {
      return "";
    }
  }

  // Stale-while-revalidate cache: last successful /api/vilki payload, so re-opening the
  // Mini App paints real cards instantly (dimmed, see .card.stale) instead of an empty
  // skeleton, while the fresh fetch races in the background and replaces it.
  const VILKI_CACHE_KEY = "vilki_cache_v1";
  function readVilkiCache() {
    try {
      const raw = localStorage.getItem(VILKI_CACHE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (e) {
      return null;
    }
  }
  function writeVilkiCache(data) {
    try {
      localStorage.setItem(VILKI_CACHE_KEY, JSON.stringify(data));
    } catch (e) {
      // best-effort only
    }
  }

  // Rolling history of arbs the Mini App has seen -- a single /api/vilki fetch only
  // ever shows the *current* scan, so a vilka that dropped out of the latest cycle
  // would otherwise vanish. History keeps the last HISTORY_MAX by lastSeen, drops
  // anything not seen for HISTORY_TTL_MS, and is shown (dimmed, with an age label)
  // below the live list.
  const VILKI_HISTORY_KEY = "vilki_history_v2";
  const HISTORY_MAX = 60;
  const HISTORY_TTL_MS = 4 * 3600 * 1000;
  const HISTORY_SHOW = 15;

  function vilkiKey(m) {
    const legs = (m.legs || []).map((l) => l.outcome_name).sort().join("|");
    return `${m.game}|${m.team_a}|${m.team_b}|${legs}`;
  }
  function readVilkiHistory() {
    try {
      return JSON.parse(localStorage.getItem(VILKI_HISTORY_KEY)) || {};
    } catch (e) {
      return {};
    }
  }
  function mergeVilkiHistory(matches) {
    const now = Date.now();
    const hist = readVilkiHistory();
    matches.forEach((m) => {
      const k = vilkiKey(m);
      const prev = hist[k];
      hist[k] = { match: m, firstSeen: (prev && prev.firstSeen) || now, lastSeen: now };
    });
    let entries = Object.entries(hist).filter(([, v]) => now - v.lastSeen <= HISTORY_TTL_MS);
    entries.sort((a, b) => b[1].lastSeen - a[1].lastSeen);
    entries = entries.slice(0, HISTORY_MAX);
    try {
      localStorage.setItem(VILKI_HISTORY_KEY, JSON.stringify(Object.fromEntries(entries)));
    } catch (e) {
      // storage full / blocked -- history is a nice-to-have
    }
  }

  // Quick filter (min-% + sport) applied client-side on top of the server's own
  // settings-driven filtering -- lets a user narrow the *current* fetch without a trip
  // to Настройки. Persisted per-viewer so it survives a reopen.
  const VILKI_FILTER_KEY = "vilki_filter_v1";
  function readVilkiFilter() {
    try {
      const f = JSON.parse(localStorage.getItem(VILKI_FILTER_KEY)) || {};
      return { minPct: f.minPct || 0, sport: f.sport || "", sort: f.sort || "pct" };
    } catch (e) {
      return { minPct: 0, sport: "", sort: "pct" };
    }
  }
  function writeVilkiFilter(f) {
    try {
      localStorage.setItem(VILKI_FILTER_KEY, JSON.stringify(f));
    } catch (e) {
      // best-effort only
    }
  }

  // Tracks the most recently *shown* high-profit match so the success haptic fires only
  // once per new find, not on every 20s poll that still shows the same one.
  let lastHighProfitKey = null;

  function shareVilkaText(m) {
    const legs = m.legs.map((l) => `${l.outcome_name}: ${l.odds} @ ${l.bookmaker}`).join("\n");
    return `${m.game_emoji} ${m.team_a} vs ${m.team_b}\n${t("profit")}${m.profit_pct.toFixed(2)}%\n\n${legs}`;
  }

  function shareVilka(m) {
    haptic("light");
    const text = shareVilkaText(m);
    const url = `https://t.me/share/url?url=&text=${encodeURIComponent(text)}`;
    if (tg && tg.openTelegramLink) tg.openTelegramLink(url);
    else window.open(url, "_blank");
  }

  function vilkaCopyText(m) {
    const legs = m.legs
      .map((l) => `${l.outcome_name}: ${l.odds} @ ${l.bookmaker} — ${fmtMoney(l.stake)}`)
      .join("\n");
    return `${m.game_emoji} ${m.team_a} vs ${m.team_b}\n${t("profit")}${m.profit_pct.toFixed(2)}% · ${fmtMoney(m.profit_amount)}\n\n${legs}`;
  }

  function renderVilkiCards(matches, opts) {
    const hist = opts && opts.historical;
    return matches
      .map((m, i) => {
        const isHigh = m.profit_pct > HIGH_PROFIT_THRESHOLD;
        const pillCls = isHigh ? "profit-pill high" : m.profit_pct >= 3 ? "profit-pill mid" : "profit-pill";
        const legs = m.legs
          .map((leg) => {
            const bk = leg.bookmaker_url
              ? `<a href="${esc(leg.bookmaker_url)}" target="_blank" rel="noopener">${esc(leg.bookmaker)}</a>`
              : esc(leg.bookmaker);
            return `<div class="leg">
              <div class="leg-name">${copyable(leg.outcome_name)}</div>
              <div class="leg-price"><b>${leg.odds}</b> · <span class="leg-bk">${bk}</span></div>
              <div class="leg-stk">${fmtMoney(leg.stake)}</div>
            </div>`;
          })
          .join("");
        const idxAttr = hist ? `data-hist-idx="${i}"` : "";
        const shareAttr = hist ? "" : `data-share-idx="${i}"`;
        const copyAttr = hist ? `data-histcopy-idx="${i}"` : `data-copyall-idx="${i}"`;
        return `
        <div class="card${isHigh ? " high-profit" : ""}${hist ? " card-hist" : ""}" ${idxAttr} style="animation-delay:${Math.min(i * 45, 360)}ms">
          <div class="card-top">
            <span class="emoji-wiggle">${m.game_emoji}</span>
            <span class="game-label">${esc(m.game_label)}</span>
            ${hist
              ? `<span class="hist-age">${esc(t("hist_seen").replace("{n}", shortAge(Date.now() - (m._lastSeen || Date.now()))))}</span>`
              : `<button type="button" class="share-btn" ${shareAttr} title="${t("share_btn")}">📤</button>`}
          </div>
          <div class="match-teams"><span class="emoji-clash">⚔️</span> ${teamBadge(m.team_a_logo, m.team_a_flag)}${copyable(m.team_a)} vs ${teamBadge(m.team_b_logo, m.team_b_flag)}${copyable(m.team_b)}</div>
          ${m.league ? `<div class="match-time"><span class="emoji-tick">🏆</span> ${esc(m.league)}</div>` : ""}
          ${m.start_time_label ? `<div class="match-time"><span class="emoji-tick">🕒</span> ${esc(m.start_time_label)}</div>` : ""}
          <div><span class="${pillCls}">${isHigh ? "‼️" : "🚀"} ${m.profit_pct.toFixed(2)}%</span></div>
          <div class="card-payout">${t("possible_win")}<b>${fmtMoney(m.profit_amount)}</b></div>
          <div class="legs-tbl">${legs}</div>
          <div class="card-foot">
            <div class="odds-warning">⚠️ ${t("odds_warning")}</div>
            <button type="button" class="copyall-btn" ${copyAttr}>${t("copy_all")}</button>
          </div>
        </div>`;
      })
      .join("");
  }

  function renderVilkiFilterBar(sports, filter) {
    const sportChips = sports
      .map(
        (s) =>
          `<button type="button" class="filter-chip${filter.sport === s.emoji ? " selected" : ""}" data-sport="${esc(s.emoji)}">${esc(s.emoji)} ${esc(s.label)}</button>`
      )
      .join("");
    return `
      <div class="filter-bar">
        <input type="number" class="filter-pct" id="filter-pct-input" placeholder="${t("filter_min_profit")}" min="0" step="0.1" value="${filter.minPct || ""}">
        <div class="filter-sort">
          <button type="button" class="sort-chip${filter.sort === "pct" ? " selected" : ""}" data-sort="pct">${t("sort_pct")}</button>
          <button type="button" class="sort-chip${filter.sort === "time" ? " selected" : ""}" data-sort="time">${t("sort_time")}</button>
        </div>
        <div class="filter-sport-row">
          <button type="button" class="filter-chip${filter.sport ? "" : " selected"}" data-sport="">${t("filter_all_sports")}</button>
          ${sportChips}
        </div>
      </div>`;
  }

  function applyVilkiFilter(matches, filter) {
    const out = matches.filter((m) => {
      if (filter.minPct && m.profit_pct < filter.minPct) return false;
      if (filter.sport && m.game_emoji !== filter.sport) return false;
      return true;
    });
    if (filter.sort === "time") {
      out.sort((a, b) => (a.start_time_utc || "9") .localeCompare(b.start_time_utc || "9") || b.profit_pct - a.profit_pct);
    } else {
      out.sort((a, b) => b.profit_pct - a.profit_pct);
    }
    return out;
  }

  function bindVilkiControls(allMatches, shownMatches, histMatches, filter) {
    const pctInput = document.getElementById("filter-pct-input");
    if (pctInput) {
      pctInput.addEventListener("change", () => {
        filter.minPct = parseFloat(pctInput.value) || 0;
        writeVilkiFilter(filter);
        renderVilkiBody(allMatches, filter);
      });
    }
    document.querySelectorAll(".filter-chip[data-sport]").forEach((chip) => {
      chip.addEventListener("click", () => {
        haptic("light");
        filter.sport = chip.dataset.sport;
        writeVilkiFilter(filter);
        renderVilkiBody(allMatches, filter);
      });
    });
    document.querySelectorAll(".sort-chip[data-sort]").forEach((chip) => {
      chip.addEventListener("click", () => {
        haptic("light");
        filter.sort = chip.dataset.sort;
        writeVilkiFilter(filter);
        renderVilkiBody(allMatches, filter);
      });
    });
    content.querySelectorAll(".share-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const m = shownMatches[Number(btn.dataset.shareIdx)];
        if (m) shareVilka(m);
      });
    });
    content.querySelectorAll(".copyall-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const isHist = btn.dataset.histcopyIdx != null;
        const m = isHist
          ? (histMatches || [])[Number(btn.dataset.histcopyIdx)]
          : shownMatches[Number(btn.dataset.copyallIdx)];
        if (!m) return;
        copyToClipboard(vilkaCopyText(m)).then((ok) => {
          haptic(ok ? "light" : "medium");
          toast(ok ? t("copied_all") : t("copy_failed"));
        });
      });
    });
  }

  // Renders the meta line + filter bar + filtered cards (or empty state) into
  // #content, and (re)binds their listeners -- shared by both the initial render and
  // every filter-change re-render so the two never drift apart.
  function renderVilkiBody(allMatches, filter, metaLineHtml, isStale) {
    const sportsSeen = new Map();
    allMatches.forEach((m) => {
      if (!sportsSeen.has(m.game_emoji)) sportsSeen.set(m.game_emoji, m.game_label);
    });
    const sports = Array.from(sportsSeen, ([emoji, label]) => ({ emoji, label }));
    const filtered = applyVilkiFilter(allMatches, filter);
    const filterBar = renderVilkiFilterBar(sports, filter);

    // Recent arbs from history that aren't in the current live scan -- shown dimmed
    // below, marked "видели N назад". Not on a stale (cached) render, to avoid mixing
    // two flavours of "old".
    let histMatches = [];
    if (!isStale) {
      const liveKeys = new Set(allMatches.map(vilkiKey));
      const hist = readVilkiHistory();
      histMatches = Object.values(hist)
        .filter((v) => !liveKeys.has(vilkiKey(v.match)))
        .map((v) => ({ ...v.match, _lastSeen: v.lastSeen }));
      histMatches = applyVilkiFilter(histMatches, filter)
        .sort((a, b) => b._lastSeen - a._lastSeen)
        .slice(0, HISTORY_SHOW);
    }

    const body = filtered.length
      ? renderVilkiCards(filtered)
      : `<div class="empty-state"><span class="empty-icon">🔍</span>${t("no_vilki")}<br>${t("check_later")}
           <button type="button" class="empty-cta" id="empty-refresh">🔄 ${t("refresh_btn")}</button></div>`;

    const histBlock = histMatches.length
      ? `<div class="hist-divider">${t("hist_recent")}</div><div class="hist-wrap">${renderVilkiCards(histMatches, { historical: true })}</div>`
      : "";

    content.innerHTML = `${metaLineHtml || ""}${filterBar}<div${isStale ? ' class="stale"' : ""}>${body}</div>${histBlock}<div class="meta-line disclaimer">${t("disclaimer")}</div>`;
    bindVilkiControls(allMatches, filtered, histMatches, filter);
    const er = document.getElementById("empty-refresh");
    if (er) er.addEventListener("click", () => { haptic("light"); loadTab("vilki", true); });

    // Success haptic once per *newly seen* high-profit find, not on every 20s poll
    // that still shows the same one.
    const topHigh = filtered.find((m) => m.profit_pct > HIGH_PROFIT_THRESHOLD);
    const key = topHigh ? `${topHigh.team_a}|${topHigh.team_b}|${topHigh.profit_pct}` : null;
    if (key && key !== lastHighProfitKey && !isStale) hapticNotify("success");
    if (!isStale) lastHighProfitKey = key;
  }

  async function renderVilki() {
    const filter = readVilkiFilter();

    // Stale-while-revalidate: paint the last cached fetch immediately (dimmed) so a
    // reopen never shows an empty skeleton if we already have something to show --
    // the real fetch below replaces it either way, success or failure.
    if (content.querySelector(".skeleton") || !content.innerHTML.trim()) {
      const cached = readVilkiCache();
      if (cached && cached.matches && cached.matches.length) {
        const staleMeta = `<div class="meta-line">${t("data_at")}${cached.checkedAt || "—"}</div>`;
        renderVilkiBody(cached.matches, filter, staleMeta, true);
      }
    }

    const data = await api("/api/vilki");
    const checkedAt = data.updated_at ? fmtMoscowTime(data.updated_at) + t("msk") : "—";
    writeVilkiCache({ matches: data.matches, checkedAt });
    mergeVilkiHistory(data.matches);
    lastVilkiFetchTs = Date.now();

    if (!data.matches.length) {
      const emptyMsg = data.daily_limit_hit ? t("daily_limit_hit") : `${t("no_vilki")}<br>${t("check_later")}`;
      content.innerHTML = `
        <div class="vilki-tools"><button type="button" class="chip open-stats-btn">📊 ${t("tab_stats")}</button></div>
        <div class="meta-line">${t("data_at")}${checkedAt}<span class="data-age" id="data-age"></span></div>
        <div class="empty-state"><span class="empty-icon">${data.daily_limit_hit ? "🔒" : "🔍"}</span>${emptyMsg}
          <button type="button" class="empty-cta" id="empty-refresh">🔄 ${t("refresh_btn")}</button></div>`;
      const er = document.getElementById("empty-refresh");
      if (er) er.addEventListener("click", () => { haptic("light"); loadTab("vilki", true); });
      lastHighProfitKey = null;
      return;
    }

    const metaLine = `<div class="vilki-tools"><button type="button" class="chip open-stats-btn">📊 ${t("tab_stats")}</button></div><div class="meta-line">${t("found_vilki")}<b>${data.matches.length}</b> (${t("data_at").toLowerCase()}${checkedAt})<span class="data-age" id="data-age"></span></div>`
      + (data.daily_limit_hit ? `<div class="daily-limit-banner">${t("daily_limit_hit")}</div>` : "");
    renderVilkiBody(data.matches, filter, metaLine, false);
  }

  function esc(s) {
    const d = document.createElement("div");
    d.textContent = s == null ? "" : String(s);
    return d.innerHTML;
  }

  // Team/outcome names are highlighted and tap-to-copy -- handy for pasting into a
  // bookmaker's own search box. data-copy carries the raw text (HTML-escaped as an
  // attribute); the visible text is separately esc()'d same as everywhere else.
  function copyable(text) {
    // esc() alone doesn't escape " -- fine for element content but not for a quoted
    // attribute value, so quotes get an extra pass here.
    const attr = esc(text).replace(/"/g, "&quot;");
    return `<span class="copyable" data-copy="${attr}">${esc(text)}</span>`;
  }

  // A real logo image wins over the plain flag emoji when both are available (e.g.
  // football, once API-Football resolves it) -- onerror falls back to hiding a broken
  // image rather than showing the browser's broken-image icon (a CDN url can 404 or
  // change without notice, see team_logos.py's module docstring).
  // crests go through /api/logo: solid backgrounds (white squares) made transparent
  const logoSrc = (u) => ((u || "").startsWith("https://") ? "/api/logo?u=" + encodeURIComponent(u) : u);
  function teamBadge(logoUrl, flag) {
    if (logoUrl) {
      return `<img class="team-logo" src="${esc(logoSrc(logoUrl))}" alt="" onerror="this.style.display='none'"> `;
    }
    if (flag) {
      return `<span class="team-flag">${flag}</span> `;
    }
    return "";
  }

  async function copyToClipboard(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) {
      // Clipboard API can be unavailable/blocked in some WebView contexts -- fall back
      // to the classic hidden-textarea + execCommand trick rather than just failing.
      try {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
        return true;
      } catch (e2) {
        return false;
      }
    }
  }

  // ---------- Новости ----------
  // Real headlines for a few popular matches -- deliberately NOT win-probability
  // predictions/percentages, see bot/webapp/news.py's module docstring for why.

  function fmtNewsTime(ts) {
    if (!ts) return "";
    try {
      return new Date(ts * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    } catch (e) {
      return "";
    }
  }

  // Proportional win/draw/loss bar with a legend underneath (colored dot + short name +
  // %) -- percentages computed explicitly (not flex:N tricks) so a 0-count segment
  // reliably collapses to 0 width instead of keeping a content-driven minimum.
  function renderH2hBar(h2h, teamA, teamB) {
    const total = h2h.total || 1;
    const pctA = (h2h.team_a_wins / total) * 100;
    const pctD = (h2h.draws / total) * 100;
    const pctB = (h2h.team_b_wins / total) * 100;
    const seg = (pct, cls) => (pct > 0 ? `<div class="h2h-bar-seg ${cls}" style="width:${pct}%"></div>` : "");
    const legendItem = (dotCls, label, pct) =>
      `<span class="h2h-legend-item"><i class="h2h-dot ${dotCls}"></i>${esc(label)} <b>${Math.round(pct)}%</b></span>`;
    return `
      <div class="h2h-bar">${seg(pctA, "h2h-bar-a")}${seg(pctD, "h2h-bar-draw")}${seg(pctB, "h2h-bar-b")}</div>
      <div class="h2h-legend">
        ${legendItem("h2h-dot-a", teamA, pctA)}
        ${legendItem("h2h-dot-draw", t("draws_label"), pctD)}
        ${legendItem("h2h-dot-b", teamB, pctB)}
      </div>`;
  }

  // Oldest-to-newest reading order (h2h.matches itself is newest-first) -- one colored
  // chip per match, result computed relative to teamA regardless of which side it
  // played on in that particular match.
  function h2hResultForTeamA(hm, teamA) {
    const aWasHome = hm.home === teamA;
    const scoreA = aWasHome ? hm.home_score : hm.away_score;
    const scoreB = aWasHome ? hm.away_score : hm.home_score;
    if (scoreA > scoreB) return "w";
    if (scoreA < scoreB) return "l";
    return "d";
  }

  function renderH2hForm(h2h, teamA) {
    const chips = h2h.matches
      .slice()
      .reverse()
      .map((hm) => {
        const result = h2hResultForTeamA(hm, teamA);
        const letter = result === "w" ? "W" : result === "l" ? "L" : "D";
        return `<span class="h2h-chip h2h-chip-${result}" title="${esc(hm.date)}: ${esc(hm.home)} ${hm.home_score}:${hm.away_score} ${esc(hm.away)}">${letter}</span>`;
      })
      .join("");
    return `<div class="h2h-form">${chips}</div>`;
  }

  // Clean vertical timeline: a rail on the left, one row per event with a minute pill,
  // an icon on the rail, then player + team. Home-team events sit on an accent dot,
  // away on a red one, so a match can be read at a glance without a cramped 0-90 track.
  function h2hEventIcon(ev) {
    const d = (ev.detail || "").toLowerCase();
    if (d.includes("red")) return "🟥";
    if (d.includes("own")) return "🥅";
    if (d.includes("penalt") && ev.emoji === "⚽") return "🎯";
    return ev.emoji || "▪️";
  }

  // API-Football sends event `detail` as an English enum -- localise it to the Mini
  // App's language. Keyword-matched (order matters: "own goal" before "goal", etc.).
  const EVENT_DETAIL = {
    ru: {
      own_goal: "Автогол", missed_pen: "Нереализованный пенальти", penalty: "Гол с пенальти",
      goal: "Гол", "2yellow": "Вторая жёлтая", yellow: "Жёлтая карточка", red: "Красная карточка",
      sub: "Замена", goal_cancelled: "Гол отменён (VAR)", goal_confirmed: "Гол засчитан (VAR)",
      pen_confirmed: "Пенальти назначен (VAR)", pen_cancelled: "Пенальти отменён (VAR)",
      card_upgrade: "Карточка изменена (VAR)",
    },
    en: {
      own_goal: "Own goal", missed_pen: "Missed penalty", penalty: "Penalty goal", goal: "Goal",
      "2yellow": "Second yellow", yellow: "Yellow card", red: "Red card", sub: "Substitution",
      goal_cancelled: "Goal cancelled (VAR)", goal_confirmed: "Goal confirmed (VAR)",
      pen_confirmed: "Penalty confirmed (VAR)", pen_cancelled: "Penalty cancelled (VAR)",
      card_upgrade: "Card upgraded (VAR)",
    },
    tg: {
      own_goal: "Голи худӣ", missed_pen: "Пеналтии аз даст рафта", penalty: "Гол аз пеналти",
      goal: "Гол", "2yellow": "Зарди дуюм", yellow: "Корти зард", red: "Корти сурх", sub: "Иваз",
      goal_cancelled: "Гол бекор шуд (VAR)", goal_confirmed: "Гол қабул шуд (VAR)",
      pen_confirmed: "Пеналти таъин шуд (VAR)", pen_cancelled: "Пеналти бекор шуд (VAR)",
      card_upgrade: "Корт тағйир ёфт (VAR)",
    },
  };
  const _EVENT_DETAIL_KEYS = [
    ["own goal", "own_goal"], ["missed penalty", "missed_pen"], ["penalty confirmed", "pen_confirmed"],
    ["penalty cancelled", "pen_cancelled"], ["goal cancelled", "goal_cancelled"],
    ["goal confirmed", "goal_confirmed"], ["card upgrade", "card_upgrade"],
    ["second yellow", "2yellow"], ["yellow card", "yellow"], ["red card", "red"],
    ["substitution", "sub"], ["penalty", "penalty"], ["normal goal", "goal"], ["goal", "goal"],
  ];
  function evDetail(raw) {
    if (!raw) return "";
    const d = raw.toLowerCase();
    const M = EVENT_DETAIL[currentLang] || EVENT_DETAIL.ru;
    for (const [kw, key] of _EVENT_DETAIL_KEYS) if (d.includes(kw)) return M[key] || raw;
    return raw;
  }
  function renderH2hTimeline(events, homeTeam) {
    const rows = events
      .slice()
      .sort((a, b) => (a.minute || 0) - (b.minute || 0))
      .map((ev) => {
        const home = ev.team === homeTeam;
        return `<div class="tl-row">
            <span class="tl-min">${ev.minute || 0}'</span>
            <span class="tl-node ${home ? "tl-home" : "tl-away"}">${h2hEventIcon(ev)}</span>
            <span class="tl-body"><b>${esc(ev.player || "")}</b>${
              ev.detail ? ` <span class="tl-detail">${esc(evDetail(ev.detail))}</span>` : ""
            }<span class="tl-team">${esc(ev.team || "")}</span></span>
          </div>`;
      })
      .join("");
    return `<div class="tl">${rows}</div>`;
  }

  // Market-implied win split -- (1/odds) per outcome, normalised. Labelled as coming
  // from bookmaker odds, not presented as an independent prediction.
  function renderImpliedBar(implied, teamA, teamB) {
    if (!implied || !implied.outcomes || !implied.outcomes.length) return "";
    const by = {};
    implied.outcomes.forEach((o) => (by[o.outcome] = o.prob));
    let rows;
    if (by[teamA] != null && by[teamB] != null) {
      rows = [[teamA, by[teamA], "h2h-bar-a", "h2h-dot-a"], [teamB, by[teamB], "h2h-bar-b", "h2h-dot-b"]];
    } else {
      rows = implied.outcomes.map((o, i) => [
        o.outcome, o.prob, i % 2 ? "h2h-bar-b" : "h2h-bar-a", i % 2 ? "h2h-dot-b" : "h2h-dot-a",
      ]);
    }
    const bar = rows.map(([, p, cls]) => `<div class="h2h-bar-seg ${cls}" style="width:${(p * 100).toFixed(1)}%"></div>`).join("");
    const legend = rows
      .map(([name, p, , dot]) => `<span class="h2h-legend-item"><i class="h2h-dot ${dot}"></i>${esc(name)} <b>${Math.round(p * 100)}%</b></span>`)
      .join("");
    return `<div class="impl-block">
        <div class="impl-sub">🎲 ${t("implied_title")}</div>
        <div class="h2h-bar">${bar}</div>
        <div class="h2h-legend">${legend}</div>
        <div class="impl-note">${t("implied_note")}</div>
      </div>`;
  }

  function renderTeamForm(form) {
    if (!form) return "";
    const chip = (r) => `h2h-chip-${r === "W" ? "w" : r === "L" ? "l" : "d"}`;
    const chips = (form.matches || [])
      .slice()
      .reverse() // matches are newest-first; show oldest→newest like the H2H strip
      .map((m) => {
        const ha = m.home_away === "home" ? "🏠" : m.home_away === "away" ? "✈️" : "";
        return `<span class="h2h-chip ${chip(m.result)}" title="${esc(`${m.date} ${ha} ${m.gf}:${m.ga} ${m.opponent}`)}">${m.result}</span>`;
      })
      .join("");
    // League position as a visible badge right next to the team name -- it used to be
    // a small grey line below the form chips and was easy to miss entirely (confirmed-
    // live complaint, 2026-09-11: read as "position isn't shown at all").
    const st = form.standing;
    const standingBadge =
      st && st.rank
        ? `<span class="standing-badge">🏆 ${st.rank} ${t("standing_label")} · ${st.points != null ? st.points : "—"} ${t("pts_short")}</span>`
        : "";
    const rows = (form.matches || [])
      .map((m) => {
        const d = m.result === "W" ? "w" : m.result === "L" ? "l" : "d";
        const ha = m.home_away === "home" ? "🏠" : m.home_away === "away" ? "✈️" : "";
        return `<div class="h2h-row"><i class="h2h-dot h2h-dot-${d === "w" ? "a" : d === "l" ? "b" : "draw"}"></i><span class="h2h-date">${esc(m.date)}</span> ${ha} <b>${m.gf}:${m.ga}</b> ${esc(m.opponent)}</div>`;
      })
      .join("");
    return `<div class="form-team">
        <div class="form-team-head"><b>${esc(form.team)}</b>${standingBadge}<span class="h2h-form">${chips}</span></div>
        <div class="form-rec">${form.wins}–${form.draws}–${form.losses} · ${t("goals_short")} ${form.gf}:${form.ga}</div>
        <div class="h2h-matches">${rows}</div>
      </div>`;
  }

  function renderFormBlock(result, teamA, teamB) {
    const impl = renderImpliedBar(result.implied, teamA, teamB);
    const fa = renderTeamForm(result.form_a);
    const fb = renderTeamForm(result.form_b);
    if (!impl && !fa && !fb) return "";
    // Both teams always get a slot -- if just one of them didn't resolve (ESPN/
    // football-data.org don't cover the same set of leagues/spellings for every club),
    // showing nothing for it read as "only one team's results loaded" (confirmed-live
    // complaint, 2026-09-11) instead of "no data for this one team". renderTeamForm's
    // own success output already names the team, so the fallback names it instead.
    const naBlock = (name) => `<div class="news-empty">${esc(name)}: ${t("form_none")}</div>`;
    return `<div class="h2h-block form-block">
        <div class="h2h-title">${t("form_title")}</div>
        ${impl}
        ${fa || naBlock(teamA)}
        ${fb || naBlock(teamB)}
      </div>`;
  }

  function renderH2hBlock(h2h, teamA, teamB) {
    if (!h2h) return `<div class="news-empty">${t("no_h2h")}</div>`;

    const recentEvents = h2h.recent_meeting_events || [];
    const eventsBlock = recentEvents.length
      ? `<div class="h2h-events">
          <div class="h2h-events-title">${t("recent_meeting_events")}</div>
          ${renderH2hTimeline(recentEvents, h2h.matches[0].home)}
        </div>`
      : "";

    return `<div class="h2h-block">
        <div class="h2h-title">📊 ${t("h2h_title")}${h2h.matches.length} <span class="h2h-title-total">/ ${t("h2h_total")}${h2h.total}</span>)</div>
        ${renderH2hBar(h2h, teamA, teamB)}
        ${renderH2hForm(h2h, teamA)}
        <div class="h2h-matches">${h2h.matches
          .map((hm) => {
            const result = h2hResultForTeamA(hm, teamA);
            const aWasHome = hm.home === teamA;
            const scoreHtml = aWasHome
              ? `<b class="h2h-score-${result}">${hm.home_score}</b>:<b class="h2h-score-${result === "w" ? "l" : result === "l" ? "w" : "d"}">${hm.away_score}</b>`
              : `<b class="h2h-score-${result === "w" ? "l" : result === "l" ? "w" : "d"}">${hm.home_score}</b>:<b class="h2h-score-${result}">${hm.away_score}</b>`;
            return `<div class="h2h-row"><i class="h2h-dot h2h-dot-${result}"></i><span class="h2h-date">${esc(hm.date)}</span> ${esc(hm.home)} ${scoreHtml} ${esc(hm.away)}</div>`;
          })
          .join("")}</div>
        ${eventsBlock}
      </div>`;
  }

  function closeAnalysis() {
    analysisModal.hidden = true;
  }
  document.getElementById("analysis-close").addEventListener("click", closeAnalysis);
  analysisModal.querySelector(".modal-backdrop").addEventListener("click", closeAnalysis);

  // Draws an 11-a-side pitch with player dots laid out by `formation` ("4-3-3").
  // Only used when lineup data is actually present (no free football source has it
  // pre-match yet -- see /api/analysis); the section is hidden otherwise.
  function renderPitch(lineup, flip) {
    if (!lineup || !Array.isArray(lineup.starters) || lineup.starters.length < 11) return "";
    const rows = String(lineup.formation || "4-3-3").split("-").map((n) => parseInt(n, 10)).filter(Boolean);
    let players = lineup.starters.slice();
    const gk = players.shift();
    const bands = [[gk]];
    rows.forEach((count) => bands.push(players.splice(0, count)));
    const n = bands.length;
    const dots = bands
      .map((band, bi) => {
        const y = flip ? 100 - ((bi + 0.5) / n) * 100 : ((bi + 0.5) / n) * 100;
        return band
          .map((p, pi) => {
            const x = ((pi + 0.5) / band.length) * 100;
            const label = esc((p && (p.shirt || p.name)) ? String(p.shirt || "").trim() || "" : "");
            const name = esc(p && p.name ? p.name.split(" ").slice(-1)[0] : "");
            return `<div class="pitch-player" style="left:${x}%;top:${y}%">
                <span class="pitch-dot">${label}</span><span class="pitch-name">${name}</span>
              </div>`;
          })
          .join("");
      })
      .join("");
    return `<div class="pitch"><div class="pitch-lines"></div>${dots}</div>`;
  }

  function renderNewsBlock(news) {
    if (!news || !news.length) return `<div class="news-empty">${t("no_fresh_news")}</div>`;
    return (
      `<div class="an-news">` +
      news
        .slice(0, 8)
        .map(
          (h) => `<div class="news-row">
            <a href="${esc(h.link)}" target="_blank" rel="noopener">${esc(h.title)}</a>
            <div class="news-meta">${esc(h.source || "")}${h.published_at ? " · " + fmtNewsTime(h.published_at) : ""}</div>
          </div>`
        )
        .join("") +
      `</div>`
    );
  }

  function renderAnalysis(result, teamA, teamB) {
    const secForm = renderFormBlock(result, teamA, teamB);
    const secH2h = renderH2hBlock(result.h2h, teamA, teamB);
    const pitchA = renderPitch(result.lineup_a, false);
    const pitchB = renderPitch(result.lineup_b, true);
    const lineupSec = pitchA || pitchB
      ? `<div class="h2h-block"><div class="h2h-title">📋 ${t("an_lineups")}</div>
           <div class="pitch-wrap">${pitchB}${pitchA}</div></div>`
      : `<div class="h2h-block"><div class="h2h-title">📋 ${t("an_lineups")}</div>
           <div class="news-empty">${t("an_lineups_none")}</div></div>`;
    return `
      <div class="an-head">
        <b>${esc(teamA)}</b> <span class="an-vs">vs</span> <b>${esc(teamB)}</b>
      </div>
      ${secForm}
      ${secH2h}
      <div class="h2h-block"><div class="h2h-title">📰 ${t("an_news")}</div>${renderNewsBlock(result.news)}</div>
      ${lineupSec}
    `;
  }

  // The server only lets a given match be analysed once per day (see /api/analysis) --
  // that's a fetch quota, not a "you may only ever look at this once" rule. So the
  // result is cached client-side per (match, day): closing the modal, leaving the tab,
  // or reopening the Mini App later the same day all reopen the SAME result instead of
  // the button just vanishing with no way back to it (confirmed-live complaint,
  // 2026-09-11 -- closing the modal left no way to see the analysis again).
  const ANALYSIS_CACHE_KEY = "analysis_cache_v1";
  function _todayStr() {
    return new Date().toISOString().slice(0, 10);
  }
  function _analysisMatchKey(teamA, teamB) {
    return `${teamA}|${teamB}`;
  }
  function readAnalysisCache() {
    try {
      return JSON.parse(localStorage.getItem(ANALYSIS_CACHE_KEY)) || {};
    } catch (e) {
      return {};
    }
  }
  function getCachedAnalysis(teamA, teamB) {
    const entry = readAnalysisCache()[_analysisMatchKey(teamA, teamB)];
    return entry && entry.date === _todayStr() ? entry.result : null;
  }
  function setCachedAnalysis(teamA, teamB, result) {
    const cache = readAnalysisCache();
    const today = _todayStr();
    cache[_analysisMatchKey(teamA, teamB)] = { date: today, result };
    Object.keys(cache).forEach((k) => {
      if (cache[k].date !== today) delete cache[k]; // don't grow forever
    });
    try {
      localStorage.setItem(ANALYSIS_CACHE_KEY, JSON.stringify(cache));
    } catch (e) {
      /* best-effort */
    }
  }

  // Deliberately not fetched for all 3 matches up front, only for the one the user
  // actually clicks on. Opens a full-screen modal.
  async function onAnalyzeClick(btn) {
    const teamA = btn.dataset.teamA;
    const teamB = btn.dataset.teamB;
    haptic("light");

    const cached = getCachedAnalysis(teamA, teamB);
    if (cached) {
      analysisBody.innerHTML = renderAnalysis(cached, teamA, teamB);
      analysisModal.hidden = false;
      return;
    }

    analysisBody.innerHTML = `<div class="sk-analysis">
        <div class="skeleton sk-line w40"></div>
        <div class="skeleton sk-block"></div>
        <div class="skeleton sk-block"></div>
        <div class="skeleton sk-block"></div>
      </div>`;
    analysisModal.hidden = false;
    try {
      const result = await api(`/api/analysis?team_a=${encodeURIComponent(teamA)}&team_b=${encodeURIComponent(teamB)}`);
      analysisBody.innerHTML = renderAnalysis(result, teamA, teamB);
      setCachedAnalysis(teamA, teamB, result);
      // Stays a real, clickable button -- reopens the cached result, doesn't refetch.
      btn.textContent = t("view_analysis");
    } catch (e) {
      closeAnalysis();
      btn.disabled = false;
      btn.textContent = t("analyze_btn");
      toast(t("error_prefix") + e.message);
    }
  }

  content.addEventListener("click", (e) => {
    const btn = e.target.closest(".analyze-btn");
    if (btn) onAnalyzeClick(btn);

    const copyEl = e.target.closest(".copyable");
    if (copyEl) {
      const text = copyEl.dataset.copy;
      copyToClipboard(text).then((ok) => {
        haptic(ok ? "light" : "medium");
        toast(ok ? `${t("copied")}${text}` : t("copy_failed"));
      });
    }
  });

  async function renderNews() {
    const [data, me] = await Promise.all([api("/api/news"), api("/api/me")]);
    meCache = me;

    if (!data.matches.length) {
      content.innerHTML = `<div class="empty-state"><span class="empty-icon">📰</span>${t("no_news_data")}</div>`;
      return;
    }

    const cards = data.matches.map((m, i) => {
      const headlines = m.headlines.length
        ? m.headlines
            .map(
              (h) => `
          <div class="news-row">
            <a href="${esc(h.link)}" target="_blank" rel="noopener">${esc(h.title)}</a>
            <div class="news-meta">${esc(h.source || "")}${h.published_at ? " · " + fmtNewsTime(h.published_at) : ""}</div>
          </div>`
            )
            .join("")
        : `<div class="news-empty">${t("no_fresh_news")}</div>`;

      // Full analysis is fetched only on click, gated to 1/day *per match* (not per
      // user -- see /api/analysis), and opens in a full-screen modal. If today's result
      // is still cached locally (getCachedAnalysis), the button stays live and reopens
      // it instead of turning into a dead "limit reached" state.
      let analyzeBlock = "";
      if (m.can_analyze) {
        const label = getCachedAnalysis(m.team_a, m.team_b) ? t("view_analysis") : t("analyze_btn");
        analyzeBlock =
          m.already_analyzed && !getCachedAnalysis(m.team_a, m.team_b)
            ? `<button type="button" class="analyze-btn" disabled>${t("daily_limit_reached")}</button>`
            : `<button type="button" class="analyze-btn" data-team-a="${esc(m.team_a)}" data-team-b="${esc(m.team_b)}">${label}</button>`;
      }

      return `
        <div class="card" style="animation-delay:${Math.min(i * 45, 360)}ms">
          <div class="match-header"><span class="emoji-wiggle">${m.game_emoji}</span><span>${esc(m.game_label)}</span></div>
          <div class="match-teams"><span class="emoji-clash">⚔️</span> ${copyable(m.team_a)} vs ${copyable(m.team_b)}</div>
          ${m.start_time_label ? `<div class="match-time"><span class="emoji-tick">🕒</span> ${esc(m.start_time_label)}</div>` : ""}
          <div class="news-list">${headlines}</div>
          ${analyzeBlock}
        </div>`;
    });

    content.innerHTML = `
      <div class="meta-line">${t("news_meta_line")}</div>
      ${cards.join("")}`;
  }

  // ---------- Калькулятор ----------
  // Pure client-side, no API -- mirrors the bot's _calculator_result_view math
  // (bot/core/arbitrage.py): arb_ratio = 1/oddsA + 1/oddsB; margin% = (1/ratio - 1)*100;
  // stake_i = bankroll * (1/odds_i) / ratio. Last inputs persisted per viewer.
  const CALC_KEY = "calc_v1";
  function readCalc() {
    try {
      return JSON.parse(localStorage.getItem(CALC_KEY)) || {};
    } catch (e) {
      return {};
    }
  }
  function writeCalc(v) {
    try {
      localStorage.setItem(CALC_KEY, JSON.stringify(v));
    } catch (e) {
      /* best-effort */
    }
  }

  function renderCalc() {
    const saved = readCalc();
    calcBody.innerHTML = `
      <div class="meta-line">${t("calc_intro")}</div>
      <div class="field">
        <label>${t("calc_bankroll")}</label>
        <input type="number" id="calc-bankroll" min="1" step="1" value="${saved.bankroll || 1000}">
        <div class="preset-row">${BANKROLL_PRESETS.map((p) => `<button type="button" class="preset-btn" data-calc-preset="${p}">${p}</button>`).join("")}</div>
      </div>
      <div class="field">
        <label>${t("calc_odds_a")}</label>
        <input type="number" id="calc-odds-a" min="1" step="0.01" placeholder="2.10" value="${saved.oddsA || ""}">
      </div>
      <div class="field">
        <label>${t("calc_odds_b")}</label>
        <input type="number" id="calc-odds-b" min="1" step="0.01" placeholder="2.05" value="${saved.oddsB || ""}">
      </div>
      <button class="save-btn" id="calc-run">${t("calc_run")}</button>
      <div id="calc-result"></div>
    `;

    calcBody.querySelectorAll("[data-calc-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("light");
        calcBody.querySelector("#calc-bankroll").value = btn.dataset.calcPreset;
      });
    });
    calcBody.querySelector("#calc-run").addEventListener("click", runCalc);
  }

  function openCalc() {
    haptic("light");
    renderCalc();
    calcModal.hidden = false;
  }
  function closeCalc() {
    calcModal.hidden = true;
  }
  calcBtn.addEventListener("click", openCalc);
  document.getElementById("calc-close").addEventListener("click", closeCalc);
  calcModal.querySelector(".modal-backdrop").addEventListener("click", closeCalc);

  function runCalc() {
    const bankroll = parseFloat(document.getElementById("calc-bankroll").value);
    const oddsA = parseFloat(document.getElementById("calc-odds-a").value);
    const oddsB = parseFloat(document.getElementById("calc-odds-b").value);
    const out = document.getElementById("calc-result");

    if (!bankroll || bankroll <= 0) {
      toast(t("err_bankroll_positive"));
      return;
    }
    if (!(oddsA > 1) || !(oddsB > 1)) {
      toast(t("calc_err_odds"));
      return;
    }
    haptic("light");
    writeCalc({ bankroll, oddsA, oddsB });

    const ratio = 1 / oddsA + 1 / oddsB;
    const marginPct = (1 / ratio - 1) * 100;
    const stakeA = (bankroll * (1 / oddsA)) / ratio;
    const stakeB = (bankroll * (1 / oddsB)) / ratio;
    const payout = stakeA * oddsA; // equal for either outcome by construction
    const isArb = marginPct > 0;

    out.innerHTML = `
      <div class="h2h-block">
        <div class="h2h-title">${isArb ? t("calc_is_arb") : t("calc_not_arb")}</div>
        <div class="calc-margin ${isArb ? "pos" : "neg"}">${t("calc_margin")}: <b>${marginPct.toFixed(2)}%</b></div>
        <div class="h2h-matches">
          <div class="h2h-row"><span class="h2h-date">${t("calc_stake_on")} 1</span> <b>${fmtMoney(stakeA)}</b> @ ${oddsA}</div>
          <div class="h2h-row"><span class="h2h-date">${t("calc_stake_on")} 2</span> <b>${fmtMoney(stakeB)}</b> @ ${oddsB}</div>
        </div>
        <div class="calc-payout">${t("calc_payout")}: <b>${fmtMoney(payout)}</b> (${fmtMoney(payout - bankroll)})</div>
        <div class="impl-note">${t("odds_warning")}</div>
      </div>`;
  }

  // ---------- Настройки ----------

  async function renderSettings() {
    const [me, bk] = await Promise.all([
      api("/api/me"),
      bookmakersCache ? Promise.resolve(bookmakersCache) : api("/api/bookmakers"),
    ]);
    meCache = me;
    bookmakersCache = bk;
    const selectedBk = me.allowed_bookmakers.length ? new Set(me.allowed_bookmakers) : new Set(bk.bookmakers.map((b) => b.key));

    const presetRow = BANKROLL_PRESETS.map(
      (p) => `<button type="button" class="preset-btn" data-preset="${p}">${p}</button>`
    ).join("");

    const horizonRows = Object.entries(TIME_HORIZON_LABELS())
      .map(
        ([days, label]) => `
        <div class="toggle-row">
          <span>${label}</span>
          <label class="switch">
            <input type="checkbox" data-horizon="${days}" ${me.time_horizons.includes(Number(days)) ? "checked" : ""}>
            <span class="slider"></span>
          </label>
        </div>`
      )
      .join("");

    const bkChips = bk.bookmakers
      .map(
        (b) => `<button type="button" class="chip ${selectedBk.has(b.key) ? "selected" : ""}" data-bk="${b.key}">${esc(b.label)}</button>`
      )
      .join("");

    content.innerHTML = `
      <div class="settings-section">
        <div class="section-title">${t("bankroll")}</div>
        <div class="field">
          <input type="number" id="bankroll-input" value="${me.bankroll}" min="1" step="1">
          <div class="preset-row">${presetRow}</div>
        </div>
      </div>

      <div class="settings-section">
        <div class="section-title">${t("profit_threshold")}</div>
        <div class="field">
          <label>${t("profit_threshold_label")}</label>
          <input type="number" id="threshold-input" value="${me.min_profit_pct}" min="0" step="0.1" placeholder="0.6">
          <div class="field-hint">${t("profit_threshold_hint")}</div>
        </div>
      </div>

      <div class="settings-section">
        <div class="section-title">${t("period")}</div>
        ${horizonRows}
      </div>

      <div class="settings-section">
        <div class="section-title">${t("my_bookmakers")}</div>
        <div class="chip-grid" id="bk-grid">${bkChips}</div>
      </div>

      <div class="settings-section">
        <div class="section-title">${t("notifications")}</div>
        <div class="toggle-row">
          <span>${t("muted_label")}</span>
          <label class="switch">
            <input type="checkbox" id="muted-input" ${me.muted ? "checked" : ""}>
            <span class="slider"></span>
          </label>
        </div>
      </div>

      <div class="save-bar"><button class="save-btn" id="save-settings-btn">${t("save")}</button></div>
    `;

    document.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("light");
        document.getElementById("bankroll-input").value = btn.dataset.preset;
      });
    });
    document.getElementById("bk-grid").addEventListener("click", (e) => {
      const chip = e.target.closest(".chip");
      if (!chip) return;
      haptic("light");
      chip.classList.toggle("selected");
    });
    document.getElementById("save-settings-btn").addEventListener("click", saveSettings);
  }

  async function saveSettings() {
    const bankroll = parseFloat(document.getElementById("bankroll-input").value);
    const minProfitPct = parseFloat(document.getElementById("threshold-input").value);
    const horizons = Array.from(document.querySelectorAll("[data-horizon]"))
      .filter((el) => el.checked)
      .map((el) => Number(el.dataset.horizon));
    const bookmakers = Array.from(document.querySelectorAll("#bk-grid .chip.selected")).map((el) => el.dataset.bk);
    const muted = document.getElementById("muted-input").checked;

    if (!bankroll || bankroll <= 0) return toast(t("err_bankroll_positive"));
    if (isNaN(minProfitPct) || minProfitPct < 0) return toast(t("err_threshold_negative"));
    if (!horizons.length) return toast(t("err_need_horizon"));
    if (!bookmakers.length) return toast(t("err_need_bookmaker"));

    try {
      await api("/api/settings", {
        method: "POST",
        body: JSON.stringify({
          bankroll,
          min_profit_pct: minProfitPct,
          time_horizons: horizons,
          allowed_bookmakers: bookmakers,
          muted,
        }),
      });
      toast(t("settings_saved"));
      hapticNotify("success");
    } catch (e) {
      toast(t("save_failed") + e.message);
      hapticNotify("error");
    }
  }

  // ---------- Статистика ----------

  function animateValue(el, target, suffix, decimals) {
    const duration = 500;
    const start = performance.now();
    function tick(now) {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3); // ease-out-cubic
      const current = target * eased;
      el.textContent = (decimals ? current.toFixed(decimals) : Math.round(current)) + suffix;
      if (t < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }

  // ---------- Подписка / оплата ----------
  // Stars & card -> Telegram's native invoice (tg.openInvoice); the bot's own
  // successful_payment handler credits it. СБП -> ЮKassa link (tg.openLink), then this
  // page polls /api/pay/sbp/<id> (the server also polls in the background).

  let sbpPollTimer = null;

  async function renderSub() {
    const d = await api("/api/subscription");
    let status;
    if (d.is_admin) status = t("sub_admin");
    else if (d.has_access && d.on_trial) status = t("sub_trial") + d.days_left;
    else if (d.has_access) status = t("sub_active") + d.days_left;
    else status = t("sub_expired");

    const methods = Object.entries(d.methods).filter(([, on]) => on).map(([m]) => m);
    const priceFor = (p, m) => (m === "stars" ? `${p.price_stars} ⭐` : `${p.price_rub} ₽`);
    const plans = d.plans
      .map(
        (p) => `
        <div class="card sub-plan${p.id === "30d_sale" ? " sub-best" : ""}">
          ${p.id === "30d_sale" ? `<span class="sub-save">${tr("save50")}</span>` : ""}
          <div class="sub-plan-head"><b>${esc(p.label)}</b><span class="sub-plan-price">${p.id === "7d_first" ? `<s class="sub-old">299 ₽</s> ` : p.id === "30d_sale" ? `<s class="sub-old">999 ₽</s> ` : ""}${p.price_rub} ₽</span></div>
          <button type="button" class="save-btn pay-open-btn">${t("pay_btn")}</button>
          <div class="sub-plan-methods" hidden>
            ${methods
              .map((m) => `<button type="button" class="chip pay-btn" data-plan="${esc(p.id)}" data-method="${m}">${m === "sbp" ? SBP_ICON + " " : ""}${t("pay_" + m)} · ${priceFor(p, m)}</button>`)
              .join("")}
          </div>
        </div>`
      )
      .join("");

    content.innerHTML = `
      <div class="section-title">${t("sub_title")}</div>
      <div class="card sub-status">${status}${
        d.referral_balance_rub > 0 ? `<div class="field-hint">${t("sub_ref_balance")}${Math.round(d.referral_balance_rub)} ₽</div>` : ""
      }</div>
      <div class="card max-what"><div class="max-what-h">💎 ${tr("max_what")}</div>
        ${["max_0", "max_1", "max_3", "max_4"].map((k) => `<div class="max-li">✅ ${tr(k)}</div>`).join("")}</div>
      <div class="sub-pitch">🧠 10 разборов матчей в день</div>
      <div class="meta-line">${methods.length ? t("sub_choose") : t("pay_no_methods")}</div>
      <div id="pay-status"></div>
      ${methods.length ? plans : ""}`;

    content.querySelectorAll(".pay-open-btn").forEach((btn) =>
      btn.addEventListener("click", () => {
        haptic("light");
        const box = btn.nextElementSibling;
        box.hidden = !box.hidden;
        btn.classList.toggle("open", !box.hidden);
      })
    );
    content.querySelectorAll(".pay-btn").forEach((btn) =>
      btn.addEventListener("click", () => startPayment(btn.dataset.plan, btn.dataset.method, btn))
    );
  }

  function setPayStatus(text) {
    const el = document.getElementById("pay-status");
    if (el) el.innerHTML = text ? `<div class="card sub-status">${text}</div>` : "";
  }

  function onPaid() {
    if (sbpPollTimer) clearInterval(sbpPollTimer);
    sbpPollTimer = null;
    hapticPattern("pay");
    toast(t("pay_done"));
    if (currentTab === "sub") loadTab("sub");
  }

  async function startPayment(planId, method, btn) {
    haptic("light");
    btn.disabled = true;
    try {
      const r = await api("/api/pay", { method: "POST", body: JSON.stringify({ plan_id: planId, method }) });
      if (r.type === "invoice") {
        if (tg && tg.openInvoice) {
          tg.openInvoice(r.link, (status) => {
            if (status === "paid") onPaid();
            else if (status === "failed") toast(t("pay_failed"));
          });
        } else {
          window.open(r.link, "_blank");
        }
      } else if (r.type === "sbp") {
        if (tg && tg.openLink) tg.openLink(r.url);
        else window.open(r.url, "_blank");
        setPayStatus(t("pay_waiting"));
        if (sbpPollTimer) clearInterval(sbpPollTimer);
        const startedAt = Date.now();
        sbpPollTimer = setInterval(async () => {
          if (Date.now() - startedAt > 15 * 60 * 1000) {
            clearInterval(sbpPollTimer);
            sbpPollTimer = null;
            return;
          }
          try {
            const st = await api(`/api/pay/sbp/${encodeURIComponent(r.payment_id)}`);
            if (st.paid) onPaid();
            else if (st.status === "canceled") {
              clearInterval(sbpPollTimer);
              sbpPollTimer = null;
              setPayStatus("");
              toast(t("pay_failed"));
            }
          } catch (e) {
            // transient -- keep polling
          }
        }, 4000);
      }
    } catch (e) {
      hapticNotify("error");
      toast(t("error_prefix") + e.message);
    } finally {
      btn.disabled = false;
    }
  }

  async function renderStats(target) {
    target = target || content;
    const s = await api("/api/stats");
    target.innerHTML = `
      <div class="section-title">${t("today")}</div>
      <div class="stat-grid stat-grid-3">
        <div class="stat-card" style="animation-delay:0ms"><div class="stat-value" data-v="${s.today_count}" data-suf="" data-dec="0">0</div><div class="stat-label">${t("stat_found_vilki")}</div></div>
        <div class="stat-card" style="animation-delay:40ms"><div class="stat-value" data-v="${s.today_avg_profit}" data-suf="%" data-dec="2">0%</div><div class="stat-label">${t("stat_avg_profit")}</div></div>
        <div class="stat-card" style="animation-delay:80ms"><div class="stat-value" data-v="${s.today_best_profit}" data-suf="%" data-dec="2">0%</div><div class="stat-label">${t("stat_best_profit")}</div></div>
      </div>
      <div class="section-title">${t("all_time")}</div>
      <div class="stat-grid">
        <div class="stat-card" style="animation-delay:120ms"><div class="stat-value" data-v="${s.alltime_count}" data-suf="" data-dec="0">0</div><div class="stat-label">${t("stat_found_vilki")}</div></div>
        <div class="stat-card" style="animation-delay:160ms"><div class="stat-value" data-v="${s.alltime_avg_profit}" data-suf="%" data-dec="2">0%</div><div class="stat-label">${t("stat_avg_profit")}</div></div>
      </div>
    `;
    target.querySelectorAll(".stat-value").forEach((el) => {
      animateValue(el, parseFloat(el.dataset.v) || 0, el.dataset.suf, Number(el.dataset.dec));
    });
  }

  // Статистика lives in a modal opened from the Вилки tab (no separate tab any more).
  const statsModal = document.getElementById("stats-modal");
  const statsBody = document.getElementById("stats-body");
  async function openStats() {
    haptic("light");
    statsBody.innerHTML = skeletons.stats;
    statsModal.hidden = false;
    try {
      await renderStats(statsBody);
    } catch (e) {
      toast(t("error_prefix") + e.message);
    }
  }
  function closeStats() {
    statsModal.hidden = true;
  }
  document.getElementById("stats-close").addEventListener("click", closeStats);
  statsModal.querySelector(".modal-backdrop").addEventListener("click", closeStats);
  content.addEventListener("click", (e) => {
    if (e.target.closest(".open-stats-btn")) openStats();
  });

  // ---------- Админ ----------

  function fmtDate(iso) {
    if (!iso) return "";
    try {
      return new Date(iso).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit" });
    } catch (e) {
      return "";
    }
  }

  // AI's own virtual bankroll: it stakes virtual money on its own confident picks,
  // goal is to grow it as much as possible -- admin-only, for fun/curiosity.
  async function renderAiBankroll() {
    const s = await api("/api/admin/ai_bankroll");
    const profit = s.balance - s.start_bankroll;
    const weekSign = s.week_profit >= 0 ? "+" : "";
    const totalSign = profit >= 0 ? "+" : "";
    const rows = s.bets.map((b) => {
      const sign = b.result === "win" ? "win" : b.result === "lose" ? "lose" : "";
      const pnl = b.result === "void" ? "↩ возврат" : b.result ? `${b.payout - b.stake >= 0 ? "+" : ""}${Math.round(b.payout - b.stake)} ₽` : `⏳ ${Math.round(b.stake)} ₽`;
      return `<div class="pk-card"><div class="pk-top"><span class="pk-league">${esc(b.league)}</span>${b.result ? `<span class="res ${sign}">${pnl}</span>` : `<span class="hb-badge">${pnl}</span>`}</div>
        <div class="pk-teams">${SPORT_EMOJI[b.sport] || ""} ${teamsLine(b)}</div>
        <div class="pk-pick">🎯 ${esc(b.label)} <span class="an-odds">@ ${Number(b.odds).toFixed(2)}</span></div>
        <div class="an-conf">${confMeter(b.confidence)}</div></div>`;
    }).join("");
    content.innerHTML = `
      <div class="st-hero">
        <div class="st-big">${Math.round(s.balance).toLocaleString("ru-RU")} ₽</div>
        <div class="st-cap">Баланс (старт — ${Math.round(s.start_bankroll).toLocaleString("ru-RU")} ₽)</div>
        <div class="ai-sub">${totalSign}${Math.round(profit).toLocaleString("ru-RU")} ₽ всего · ${s.bets_settled} ставок: ${s.wins} ✅ / ${s.losses} ❌${s.voids ? ` / ${s.voids} ↩` : ""}</div>
      </div>
      <div class="ws-block"><div class="an-h">📅 За эту неделю</div>
        <div class="ws-main"><b>${weekSign}${Math.round(s.week_profit).toLocaleString("ru-RU")} ₽</b> · ${s.week_bets} ставок</div></div>
      ${s.value ? `<div class="ws-block"><div class="an-h">💎 Банк «ценных» ставок (тест с ${esc(s.value.start.slice(8, 10) + "." + s.value.start.slice(5, 7))})</div>
        <div class="ws-main"><b>${s.value.profit >= 0 ? "+" : ""}${s.value.profit.toLocaleString("ru-RU")} ₽</b> · ${s.value.bets} ставок по 1000 ₽: ${s.value.wins} ✅ / ${s.value.bets - s.value.wins} ❌${s.value.pending ? ` · ⏳ ${s.value.pending}` : ""}</div>
        <div class="ai-sub">Только победитель, где ИИ видит шанс на ${s.value.edge}+ п.п. выше букмекера</div></div>` : ""}
      ${s.pending_bets ? `<div class="ai-sub">⏳ В игре: ${s.pending_bets} ставок на ${Math.round(s.pending_stake).toLocaleString("ru-RU")} ₽</div>` : ""}
      <div id="bank-chart"></div>
      <h3 class="sec-h">Лента ставок</h3>
      ${rows || `<div class="ai-empty">Пока ни одной ставки</div>`}
      <button type="button" class="btn-ghost wide" id="bank-back">← К админке</button>`;
    document.getElementById("bank-back").addEventListener("click", renderAdmin);
    try {
      const ser = await api("/api/ai/stats_series");
      const bk = ser.bank || [];
      const el = document.getElementById("bank-chart");
      if (el && bk.length >= 2) el.innerHTML = neonChart(bk.map((x) => x.v), { title: "💰 Банк ИИ, ₽", labels: bk.map((x) => x.d.slice(8, 10) + "." + x.d.slice(5, 7)), c1: "#ffb347", c2: "#ff5ce1" });
    } catch (e) { /* chart is extra */ }
  }

  async function renderAdmin() {
    const s = await api("/api/admin/stats");

    const paymentsRows = s.payments.length
      ? s.payments
          .map(
            (p) =>
              `<div class="admin-row"><span>${esc(p.provider)} · ${esc(p.currency)}</span><span>${p.count}${t("admin_units")}${fmtMoney(p.total)}</span></div>`
          )
          .join("")
      : `<div class="news-empty">${t("admin_no_payments")}</div>`;

    const sourcesRows = s.acquisition_sources.length
      ? s.acquisition_sources
          .map(
            (a) => `<div class="admin-row"><span>${esc(a.source || t("admin_organic"))}</span><span>${a.count}</span></div>`
          )
          .join("")
      : `<div class="news-empty">${t("admin_no_data")}</div>`;

    const usersRows = s.recent_users.length
      ? s.recent_users
          .map(
            (u) => `<div class="admin-user-row">
              <div class="admin-user-top">
                <span>${whoName(u)}${u.acquisition_source ? ` <span class="admin-tag">${esc(u.acquisition_source)}</span>` : ""}</span>
                <span>${u.has_access ? "✅" : "⛔"}</span>
              </div>
              <div class="admin-user-period">${fmtDate(u.access_start)} — ${fmtDate(u.access_end)}</div>
            </div>`
          )
          .join("")
      : `<div class="news-empty">${t("admin_no_users")}</div>`;

    content.innerHTML = `
      <button type="button" class="pro-buy wide" id="admin-bank-btn" style="margin-bottom:10px">🤖 ИИ-банк — виртуальные 10 000 ₽</button>
      <button type="button" class="btn-ghost wide" id="admin-subs-btn" style="margin-bottom:10px">💎 Подписки — кто подписан</button>
      <button type="button" class="btn-ghost wide" id="admin-funnel-btn" style="margin-bottom:10px">🔻 Воронка — где уходят люди</button>
      <button type="button" class="btn-ghost wide" id="admin-activity-btn" style="margin-bottom:10px">📊 Активность за сегодня</button>
      <button type="button" class="btn-ghost wide" id="admin-userpicks-btn" style="margin-bottom:10px">📋 Разборы пользователей</button>
      
      <div class="section-title">${t("admin_users")}</div>
      <div class="stat-grid">
        <div class="stat-card"><div class="stat-value" data-v="${s.total_users}" data-suf="" data-dec="0">0</div><div class="stat-label">${t("admin_total")}</div></div>
        <div class="stat-card"><div class="stat-value" data-v="${s.on_trial}" data-suf="" data-dec="0">0</div><div class="stat-label">${t("admin_on_trial")}</div></div>
        <div class="stat-card"><div class="stat-value" data-v="${s.has_access}" data-suf="" data-dec="0">0</div><div class="stat-label">${t("admin_has_access")}</div></div>
        <div class="stat-card"><div class="stat-value" data-v="${s.expired}" data-suf="" data-dec="0">0</div><div class="stat-label">${t("admin_expired")}</div></div>
        <div class="stat-card"><div class="stat-value" data-v="${s.active_notifications}" data-suf="" data-dec="0">0</div><div class="stat-label">${t("admin_notifications_on")}</div></div>
        <div class="stat-card"><div class="stat-value" data-v="${s.referred_count}" data-suf="" data-dec="0">0</div><div class="stat-label">${t("admin_referred")}</div></div>
      </div>

      <div class="section-title">🧠 ИИ-аналитика</div>
      <div class="stat-grid">
        <div class="stat-card"><div class="stat-value" data-v="${s.ai ? s.ai.uses_today : 0}" data-suf="" data-dec="0">0</div><div class="stat-label">Разборов сегодня</div></div>
        <div class="stat-card"><div class="stat-value" data-v="${s.ai ? s.ai.users_today : 0}" data-suf="" data-dec="0">0</div><div class="stat-label">Пользователей сегодня</div></div>
        <div class="stat-card"><div class="stat-value" data-v="${s.ai ? s.ai.analyses_total : 0}" data-suf="" data-dec="0">0</div><div class="stat-label">Матчей разобрано всего</div></div>
        <div class="stat-card"><div class="stat-value" data-v="${s.ai && s.ai.settled ? Math.round((s.ai.wins / s.ai.settled) * 100) : 0}" data-suf="%" data-dec="0">0</div><div class="stat-label">Проходимость (${s.ai ? s.ai.wins : 0}/${s.ai ? s.ai.settled : 0})</div></div>
      </div>

      <div class="section-title">${t("admin_payments")}</div>
      <div class="card">${paymentsRows}</div>

      <div class="section-title">${t("admin_sources")}</div>
      <div class="card">${sourcesRows}</div>

      <div class="section-title">${t("admin_recent_users")}</div>
      <div class="card">${usersRows}</div>
    `;
    content.querySelectorAll(".stat-value").forEach((el) => {
      animateValue(el, parseFloat(el.dataset.v) || 0, el.dataset.suf, Number(el.dataset.dec));
    });
     wireAdminBankBtn();
  }

  // ---------- Subscription gate ----------
  // Mirrors the button bot UI's SubscriptionGateMiddleware (see
  // handlers/commands.py) -- /api/me reports channel_required/is_subscribed, and every
  // OTHER endpoint independently 403s server-side if not subscribed (see
  // _require_subscribed in webapp/api.py), so this is UX, not the actual enforcement.

  function renderSubscriptionGate(channelUsername) {
    document.querySelectorAll(".tab").forEach((b) => (b.disabled = true));
    content.innerHTML = `
      <div class="empty-state gate-state">
        <span class="empty-icon">🔒</span>
        <div class="gate-title">${t("gate_title")}</div>
        <div class="gate-text">${t("gate_text")} <b>@${esc(channelUsername)}</b></div>
        <a class="save-btn gate-link-btn" href="https://t.me/${esc(channelUsername)}" target="_blank" rel="noopener">${t("gate_subscribe")}</a>
        <button class="gate-check-btn" id="gate-check-btn">${t("gate_check")}</button>
      </div>`;
    document.getElementById("gate-check-btn").addEventListener("click", async () => {
      haptic("light");
      const btn = document.getElementById("gate-check-btn");
      btn.disabled = true;
      btn.textContent = t("loading");
      try {
        const me = await api("/api/me");
        meCache = me;
        if (me.is_subscribed) {
          boot();
        } else {
          toast(t("gate_not_yet"));
          btn.disabled = false;
          btn.textContent = t("gate_check");
        }
      } catch (e) {
        toast(t("error_prefix") + e.message);
        btn.disabled = false;
        btn.textContent = t("gate_check");
      }
    });
  }

  // ---------- init ----------

  // One-off "Привет, <имя>!" toast on every entry, using the Telegram first name.
  function greet() {
    try {
      const u = tg && tg.initDataUnsafe && tg.initDataUnsafe.user;
      const name = (u && u.first_name ? String(u.first_name) : "").trim();
      toast(name ? `${t("hi")}, ${name}! 👋` : `${t("hi")}! 👋`);
    } catch (e) {
      // greeting is cosmetic -- never let it break boot
    }
  }

  async function boot() {
    document.querySelectorAll(".tab").forEach((b) => (b.disabled = false));
    let me;
    try {
      me = await api("/api/me");
    } catch (e) {
      toast(t("error_prefix") + e.message);
      content.innerHTML = skeletons.vilki;
      loadTab("vilki"); // best effort -- lets a real endpoint error surface normally
      hideSplash();
      return;
    }
    meCache = me;
    // The bot's language setting is the source of truth (shared with the Mini App).
    if (SUPPORTED_LANGS.includes(me.language) && me.language !== currentLang) {
      currentLang = me.language;
      try { localStorage.setItem("lang", currentLang); } catch (e) { /* convenience only */ }
      applyStaticLabels();
    }
    hideSplash();
    greet();
    if (me.channel_required && !me.is_subscribed) {
      renderSubscriptionGate(me.channel_username);
      return;
    }
    // Admin tab is hidden in the markup by default -- only unhidden once /api/me
    // confirms is_admin, so a non-admin never even sees the tab exist.
    if (me.is_admin) document.getElementById("admin-tab").hidden = false;

    // Reopen on the tab the user left, if it still exists / is allowed.
    let startTab = "home"; // AI-first redesign (2026-10-02): always open on home
    try {
      const saved = localStorage.getItem("last_tab");
      const ok = Array.from(document.querySelectorAll(".tab")).some(
        (b) => !b.hidden && b.dataset.tab === saved
      );
      if (ok && saved === "home") startTab = saved;
    } catch (e) {
      /* default vilki */
    }
    currentTab = startTab;
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === startTab));
    updateScreenHead(startTab);
    content.innerHTML = skeletons[startTab] || "";
    loadTab(startTab);
    if (!refreshTimer) {
      refreshTimer = setInterval(() => {
        if (currentTab === "vilki") loadTab("vilki");
      }, 60000);
    }
    startDataAgeTicker();
    maybeShowHint();
  }

  // "обновлено N назад" -- refreshes the #data-age span every few seconds so the
  // freshness of the Вилки list is always visible without another fetch.
  let lastVilkiFetchTs = 0;
  function ageText(ms) {
    const s = Math.max(0, Math.round(ms / 1000));
    if (s < 60) return t("age_now").replace("{n}", s);
    const m = Math.round(s / 60);
    return t("age_min").replace("{n}", m);
  }
  function shortAge(ms) {
    const s = Math.max(0, Math.round(ms / 1000));
    if (s < 60) return `${s} ${t("u_sec")}`;
    const m = Math.round(s / 60);
    if (m < 60) return `${m} ${t("u_min")}`;
    return `${Math.round(m / 60)} ${t("u_hr")}`;
  }
  function startDataAgeTicker() {
    setInterval(() => {
      const el = document.getElementById("data-age");
      if (el && lastVilkiFetchTs) el.textContent = " · " + ageText(Date.now() - lastVilkiFetchTs);
    }, 5000);
  }

  function maybeShowHint() {
    try {
      if (localStorage.getItem("hint_v1")) return;
    } catch (e) {
      return;
    }
    return; // swipe hint retired with the home + bottom-nav layout (2026-10-02)
  }
  function showHintBar() {
    const bar = document.createElement("div");
    bar.className = "hint-bar";
    bar.innerHTML = `<span>${esc(t("hint_swipe"))}</span><button type="button">${esc(t("hint_ok"))}</button>`;
    bar.querySelector("button").addEventListener("click", () => {
      bar.remove();
      try {
        localStorage.setItem("hint_v1", "1");
      } catch (e) {
        /* ignore */
      }
    });
    document.body.appendChild(bar);
    setTimeout(() => bar.isConnected && bar.remove(), 12000);
  }

  // ================= AI home (2026-10-02 redesign) =================
  // Home screen in the style the owner asked for: welcome tiles, MAX cards, bottom nav.
  // Every number shown is real: hit-rate only from settled picks (never a made-up %).
  // Texts are in HL (ru/en/tg) and follow the language picker; AI-generated analysis text
  // itself stays in Russian (one shared cached analysis per match).
  const HL = {
    ru: {
      brand_sub: "ИИ ПРОГНОЗЫ", trial_on: "Пробный MAX — осталось {n} дн. В пробном MAX — 5 разборов в день, после покупки MAX — 10 в день!", exf_bonus: "Бонусных экспрессов за друзей: {n}", inv_h: "👥 Пригласите друга", inv_t: "За каждого друга: <b>+{d} дня MAX</b> и <b>+{e} экспресс</b> сразу.", inv_btn: "📨 Пригласить друга", inv_share: "Матч Радар — ИИ-прогнозы и экспрессы на спорт. Заходи:", exf_btn: "🔍 Найти экспресс", exf_busy: "⏳ ИИ собирает экспресс…", exf_mine: "Мои экспрессы", exf_one: "Ваш экспресс", exf_all: "Экспрессы дня", ai_buy: "💎 Купите подписку MAX, чтобы смотреть прогнозы и разборы матчей", exf_max_only: "🔒 Поиск — только с подпиской MAX", exf_buy: "💎 Купите подписку MAX, чтобы искать экспрессы", exf_unlim: "Админ: без ограничений", exf_free: "Бесплатно: 1 экспресс раз в 3 дня", exf_left: "Осталось сегодня: {n} из {l}", exf_next: "Следующий экспресс: {t}", exf_more: "⚡ MAX — 2 экспресса каждый день", ws_title: "🏁 Угадан победитель", ws_sub: "{w} из {n} матчей", ws_pred: "ИИ: победит", vd_title: "🏁 Итог ИИ", vd_win: "Победит <b>{t}</b> — <b>{p}%</b>", vd_draw: "Ничья — <b>{p}%</b>", vd_other: "{t} — {p}%", vd_other_draw: "Ничья — {p}%", vd_pick: "Уверенная ставка ИИ", vd_pick_risky: "Ставка ИИ (рискованная)", vd_note: "⚠️ Это только наш анализ ИИ, а не гарантия результата. Решение о ставке вы принимаете сами. 18+", all_sports: "Все", all_countries: "Все страны",
      vk_on: "Поиск вилок запущен", vk_stop: "Стоп", vk_stopped: "Поиск вилок остановлен", vk_until: "до {d}", vk_off: "Поиск вилок выключен", vk_start: "Запустить на {n} дня", vk_started: "Поиск вилок запущен на {n} дня",
      t_ai: "ИИ-Прогнозы", t_picks: "Мои прогнозы", t_express: "Экспрессы", t_vilki: "Вилки",
      t_settings: "Настройки вилок", t_sub: "MAX-доступ", t_admin: "Админ-панель", t_help: "Помощь", t_aistats: "Статистика ИИ",
      nav_help: "Помощь", nav_support: "Поддержка", support_na: "Поддержка временно недоступна",
      hb_collect: "🆕 Статистика копится: {n}/{m}", hb_rate: "📊 {p}% проходимость · {n} матчей",
      welcome: "Добро пожаловать!", tile_help: "Помощь", tile_stats: "Статистика", tile_admin: "Админ",
      max_access: "MAX-доступ", buy: "Оформить",
      c_ai1: "🎯 Разбор матчей", c_ai2: "⚽🏀🥊 9 видов спорта", c_ai3: "💰 Ищем ценность в линии",
      c_ex_badge: "{n} на сегодня", c_ex1: "🤖 Отбор через ИИ", c_ex2: "💰 Кэф x2–x6", c_ex3: "🔥 Каждый день новые",
      hot: "🔥 ХИТ", c_pk1: "📋 Прогнозы дня", c_pk2: "📝 С обоснованием", c_pk3: "📊 Честная статистика",
      c_vk_badge: "{n} сейчас", c_vk1: "🏦 9 букмекеров", c_vk2: "⏱ Раз в минуту", c_vk3: "🧮 Расчёт ставок",
      note: "Аналитика, а не гарантия выигрыша. 18+",
      st_cap: "проходимость ИИ-прогнозов", st_won: "{w} из {n} прогнозов зашли",
      st_wait: "Считаем честно: цифра появится после {m} сыгранных матчей (сейчас {n})",
      st_played: "сыграно", st_win: "зашло", st_lose: "не зашло", recent: "Последние результаты",
      st_none: "Пока нет сыгранных матчей с прогнозами ИИ.",
      conf_vlow: "очень низкая", conf_low: "низкая", conf_mid: "средняя", conf_high: "высокая", conf_vhigh: "очень высокая",
      quota: "Сегодня разобрано: <b>{u}/{l}</b>", unlimited: "Без ограничений",
      ask_h: "🧠 Узнать шансы на матч", team1: "Команда 1", team2: "Команда 2", shot: "📷 Скриншот",
      analyze: "Анализировать", or_pick: "Или выберите матч из линии", no_matches: "Сейчас нет ближайших матчей в линии. Загляните чуть позже или выберите другой вид спорта ⬆️",
      analyzed: "✓ разобран", need_teams: "Введите обе команды или загрузите скриншот",
      reading: "Читаю скриншот…", found: "Нашёл матч: {a} — {b}",
      draw: "Ничья", loading: "ИИ анализирует матч…", loading_sub: "Форма, личные встречи, новости и линия. До минуты.",
      pick: "🎯 Прогноз ИИ", verdict: "🎯 Вывод ИИ", confidence: "Уверенность:",
      no_line: "Матча нет в линии букмекеров — разбор без коэффициентов.",
      p_ai: "📊 Шансы по оценке ИИ", p_market: "🏦 Шансы по коэффициентам букмекеров",
      summary: "📋 Кратко", factors: "🔎 Ключевые факторы", injuries: "🚑 Травмы и составы",
      motivation: "🔥 Мотивация", risks: "⚠️ Риски",
      an_foot: "Коэффициенты на момент анализа — проверяйте у букмекера. Аналитика, а не гарантия. 18+",
      back_list: "‹ К списку матчей", won: "✅ Зашёл", lost: "❌ Не зашёл", pick_locked: "🔒 Прогноз доступен в MAX",
      pk_note: "Считаем только по результатам сыгранных матчей.", open_picks: "🔓 Открыть прогнозы — MAX",
      upcoming: "Ближайшие матчи", pk_wait: "ИИ готовит прогнозы — загляните чуть позже.",
      ex_intro: "Экспресс собирается из прогнозов ИИ с уверенностью «средняя» и выше на разные матчи, общий кэф от 2 до 6. Экспресс проигрывает, если не зашла хоть одна ставка.",
      open_ex: "🔓 Открыть экспрессы — MAX", ex_wait: "Пока мало прогнозов для экспресса — ИИ разбирает матчи в течение дня.",
      ex_n: "Экспресс №{n}", ex_odds: "кэф {k}", hidden: "🔒 скрыто",
      h_ai: "🧠 ИИ-Прогнозы", h_ai_t: "Выберите матч или введите две команды (можно скриншот) — ИИ соберёт форму команд, таблицу, личные встречи, свежие новости, травмы и коэффициенты и даст шансы в процентах и одну ставку с объяснением.",
      h_st: "📊 Честная статистика", h_st_t: "Каждый прогноз сохраняется и после матча сверяется со счётом. Проходимость считается только по сыгранным матчам.",
      h_ex: "📈 Экспрессы и готовые прогнозы", h_ex_t: "ИИ каждый день сам разбирает топовые матчи. Из лучших прогнозов собираются экспрессы с кэфом 2–6.",
      h_lim: "🎟 Лимиты", h_lim_t: "Разборы матчей — только с MAX: до 10 в день. Новым пользователям — MAX на 1 день бесплатно (до 5 разборов в день). Повторно открыть уже разобранный сегодня матч — бесплатно.",
      h_vk: "⚡ Вилки", h_vk_t: "Отдельный раздел: расхождения коэффициентов у 9 лицензированных БК, настройки ⚙️, калькулятор 🧮 и статистика 📊 — вверху экрана «Вилки».",
      h_lang: "🌐 Язык", h_support: "🎧 Написать в поддержку",
      h_note: "Сервис — аналитика: он не принимает ставки и не гарантирует выигрыш. 18+",
    },
    en: {
      brand_sub: "AI FORECASTS", trial_on: "Free trial MAX — {n} days left. Trial MAX gives 5 analyses a day, paid MAX — 10 a day!", exf_bonus: "Bonus accumulators from friends: {n}", inv_h: "👥 Invite a friend", inv_t: "For every friend: <b>+{d} days of MAX</b> and <b>+{e} accumulator</b> right away.", inv_btn: "📨 Invite a friend", inv_share: "Match Radar — AI sports forecasts and accumulators. Join:", exf_btn: "🔍 Find an accumulator", exf_busy: "⏳ AI is building it…", exf_mine: "My accumulators", exf_one: "Your accumulator", exf_all: "Accumulators of the day", ai_buy: "💎 Get MAX to see forecasts and match analysis", exf_max_only: "🔒 Search is MAX only", exf_buy: "💎 Get MAX to search for accumulators", exf_unlim: "Admin: unlimited", exf_free: "Free: 1 accumulator every 3 days", exf_left: "Left today: {n} of {l}", exf_next: "Next accumulator: {t}", exf_more: "⚡ MAX — 2 accumulators every day", ws_title: "🏁 Winner predicted", ws_sub: "{w} of {n} matches", ws_pred: "AI: winner", vd_title: "🏁 AI verdict", vd_win: "<b>{t}</b> wins — <b>{p}%</b>", vd_draw: "Draw — <b>{p}%</b>", vd_other: "{t} — {p}%", vd_other_draw: "Draw — {p}%", vd_pick: "AI confident bet", vd_pick_risky: "AI bet (risky)", vd_note: "⚠️ This is purely our AI analysis, not a guarantee of the result. The betting decision is yours. 18+", all_sports: "All", all_countries: "All countries",
      vk_on: "Arb search is on", vk_stop: "Stop", vk_stopped: "Arb search stopped", vk_until: "until {d}", vk_off: "Arb search is off", vk_start: "Start for {n} days", vk_started: "Arb search started for {n} days",
      t_ai: "AI Forecasts", t_picks: "Ready picks", t_express: "Accumulators", t_vilki: "Arbs",
      t_settings: "Arb settings", t_sub: "MAX access", t_admin: "Admin panel", t_help: "Help", t_aistats: "AI statistics",
      nav_help: "Help", nav_support: "Support", support_na: "Support is temporarily unavailable",
      hb_collect: "🆕 Collecting stats: {n}/{m}", hb_rate: "📊 {p}% hit rate · {n} matches",
      welcome: "Welcome!", tile_help: "Help", tile_stats: "Statistics", tile_admin: "Admin",
      max_access: "MAX access", buy: "Get MAX",
      c_ai1: "🎯 Match analysis", c_ai2: "⚽🏀🥊 9 sports", c_ai3: "💰 Value in the line",
      c_ex_badge: "{n} today", c_ex1: "🤖 Picked by AI", c_ex2: "💰 Odds x2–x6", c_ex3: "🔥 New every day",
      hot: "🔥 HOT", c_pk1: "📋 Picks of the day", c_pk2: "📝 With reasoning", c_pk3: "📊 Honest stats",
      c_vk_badge: "{n} now", c_vk1: "🏦 9 bookmakers", c_vk2: "⏱ Every minute", c_vk3: "🧮 Stake calculator",
      note: "Analytics, not a guarantee of winning. 18+",
      st_cap: "AI forecast hit rate", st_won: "{w} of {n} forecasts won",
      st_wait: "Counted honestly: the figure appears after {m} played matches (now {n})",
      st_played: "played", st_win: "won", st_lose: "lost", recent: "Latest results",
      st_none: "No played matches with AI forecasts yet.",
      conf_vlow: "very low", conf_low: "low", conf_mid: "medium", conf_high: "high", conf_vhigh: "very high",
      quota: "Analysed today: <b>{u}/{l}</b>", unlimited: "Unlimited",
      ask_h: "🧠 Get match chances", team1: "Team 1", team2: "Team 2", shot: "📷 Screenshot",
      analyze: "Analyse", or_pick: "Or pick a match from the line", no_matches: "No upcoming matches in the line right now.",
      analyzed: "✓ analysed", need_teams: "Enter both teams or upload a screenshot",
      reading: "Reading screenshot…", found: "Found the match: {a} — {b}",
      draw: "Draw", loading: "AI is analysing the match…", loading_sub: "Form, head-to-head, news and the line. Up to a minute.",
      pick: "🎯 AI forecast", verdict: "🎯 AI verdict", confidence: "Confidence:",
      no_line: "The match is not in the bookmakers' line — analysis without odds.",
      p_ai: "📊 Chances (AI estimate)", p_market: "🏦 Chances from bookmaker odds",
      summary: "📋 Summary", factors: "🔎 Key factors", injuries: "🚑 Injuries and line-ups",
      motivation: "🔥 Motivation", risks: "⚠️ Risks",
      an_foot: "Odds as of the analysis — check them at the bookmaker. Analytics, not a guarantee. 18+",
      back_list: "‹ Back to matches", won: "✅ Won", lost: "❌ Lost", pick_locked: "🔒 Forecast available in MAX",
      pk_note: "Counted only from played matches.", open_picks: "🔓 Unlock picks — MAX",
      upcoming: "Upcoming matches", pk_wait: "AI is preparing forecasts — check back a bit later.",
      ex_intro: "An accumulator is built from AI forecasts with medium or high confidence on different matches, total odds 2 to 6. It loses if any single leg loses.",
      open_ex: "🔓 Unlock accumulators — MAX", ex_wait: "Not enough forecasts for an accumulator yet — AI analyses matches during the day.",
      ex_n: "Accumulator #{n}", ex_odds: "odds {k}", hidden: "🔒 hidden",
      h_ai: "🧠 AI Forecasts", h_ai_t: "Pick a match or type two teams (or upload a screenshot) — AI gathers form, table, head-to-head, fresh news, injuries and odds, and gives win chances in % plus one bet with reasoning.",
      h_st: "📊 Honest statistics", h_st_t: "Every forecast is saved and checked against the final score. The hit rate counts played matches only.",
      h_ex: "📈 Accumulators and ready picks", h_ex_t: "Every day AI analyses top matches by itself. The best forecasts are combined into accumulators with odds 2–6.",
      h_lim: "🎟 Limits", h_lim_t: "Match analyses are MAX-only: up to 10 a day (free trial MAX — 5 a day). Re-opening a match already analysed today is free.",
      h_vk: "⚡ Arbs", h_vk_t: "A separate section: odds differences across 9 licensed bookmakers, with settings ⚙️, calculator 🧮 and stats 📊 at the top of the Arbs screen.",
      h_lang: "🌐 Language", h_support: "🎧 Contact support",
      h_note: "The service is analytics: it does not accept bets and does not guarantee winnings. 18+",
    },
    tg: {
      brand_sub: "ПЕШГӮИҲОИ AI", trial_on: "MAX-и озмоишӣ — {n} рӯз монд. Дар озмоишӣ 5 таҳлил дар як рӯз, пас аз харид — 10!", exf_bonus: "Экспрессҳои бонусӣ барои дӯстон: {n}", inv_h: "👥 Дӯстро даъват кунед", inv_t: "Барои ҳар дӯст: <b>+{d} рӯз MAX</b> ва <b>+{e} экспресс</b>.", inv_btn: "📨 Даъвати дӯст", inv_share: "Матч Радар — пешгӯиҳои ИИ барои варзиш. Биё:", exf_btn: "🔍 Ёфтани экспресс", exf_busy: "⏳ ИИ экспресс ҷамъ мекунад…", exf_mine: "Экспрессҳои ман", exf_one: "Экспресси шумо", exf_all: "Экспрессҳои рӯз", ai_buy: "💎 Барои дидани пешгӯиҳо MAX харед", exf_max_only: "🔒 Ҷустуҷӯ — танҳо бо MAX", exf_buy: "💎 Барои ҷустуҷӯи экспресс MAX харед", exf_unlim: "Админ: бе маҳдудият", exf_free: "Ройгон: 1 экспресс дар 3 рӯз", exf_left: "Имрӯз монд: {n} аз {l}", exf_next: "Экспресси навбатӣ: {t}", exf_more: "⚡ MAX — 2 экспресс ҳар рӯз", ws_title: "🏁 Ғолиб дуруст", ws_sub: "{w} аз {n} бозӣ", ws_pred: "ИИ: ғолиб", vd_title: "🏁 Хулосаи ИИ", vd_win: "<b>{t}</b> мебарад — <b>{p}%</b>", vd_draw: "Мусовӣ — <b>{p}%</b>", vd_other: "{t} — {p}%", vd_other_draw: "Мусовӣ — {p}%", vd_pick: "Ставкаи боэътимоди ИИ", vd_pick_risky: "Ставкаи ИИ (хатарнок)", vd_note: "⚠️ Ин танҳо таҳлили ИИ аст, на кафолати натиҷа. Қарорро худатон мебароред. 18+", all_sports: "Ҳама", all_countries: "Ҳамаи кишварҳо",
      vk_on: "Ҷустуҷӯи вилка фаъол аст", vk_stop: "Қатъ", vk_stopped: "Ҷустуҷӯи вилка қатъ шуд", vk_until: "то {d}", vk_off: "Ҷустуҷӯи вилка хомӯш аст", vk_start: "Барои {n} рӯз оғоз", vk_started: "Ҷустуҷӯи вилка барои {n} рӯз оғоз шуд",
      t_ai: "Пешгӯиҳои ИИ", t_picks: "Пешгӯиҳои тайёр", t_express: "Экспрессҳо", t_vilki: "Вилкаҳо",
      t_settings: "Танзимоти вилка", t_sub: "Дастрасии MAX", t_admin: "Панели админ", t_help: "Кумак", t_aistats: "Омори ИИ",
      nav_help: "Кумак", nav_support: "Дастгирӣ", support_na: "Дастгирӣ муваққатан дастнорас аст",
      hb_collect: "🆕 Омор ҷамъ мешавад: {n}/{m}", hb_rate: "📊 {p}% гузариш · {n} бозӣ",
      welcome: "Хуш омадед!", tile_help: "Кумак", tile_stats: "Омор", tile_admin: "Админ",
      max_access: "Дастрасии MAX", buy: "Харидан",
      c_ai1: "🎯 Таҳлили бозиҳо", c_ai2: "⚽🏀🥊 9 намуди варзиш", c_ai3: "💰 Арзиш дар хат",
      c_ex_badge: "{n} барои имрӯз", c_ex1: "🤖 Интихоби ИИ", c_ex2: "💰 Коэф x2–x6", c_ex3: "🔥 Ҳар рӯз нав",
      hot: "🔥 ХИТ", c_pk1: "📋 Пешгӯиҳои рӯз", c_pk2: "📝 Бо асос", c_pk3: "📊 Омори ростқавлона",
      c_vk_badge: "{n} ҳоло", c_vk1: "🏦 9 букмекер", c_vk2: "⏱ Ҳар дақиқа", c_vk3: "🧮 Ҳисоби ставка",
      note: "Таҳлил аст, на кафолати бурд. 18+",
      st_cap: "гузариши пешгӯиҳои ИИ", st_won: "аз {n} пешгӯӣ {w} гузашт",
      st_wait: "Ростқавлона ҳисоб мекунем: рақам пас аз {m} бозии анҷомёфта пайдо мешавад (ҳоло {n})",
      st_played: "бозида шуд", st_win: "гузашт", st_lose: "нагузашт", recent: "Натиҷаҳои охирин",
      st_none: "Ҳоло бозиҳои анҷомёфта бо пешгӯии ИИ нест.",
      conf_vlow: "хеле паст", conf_low: "паст", conf_mid: "миёна", conf_high: "баланд", conf_vhigh: "хеле баланд",
      quota: "Имрӯз таҳлил шуд: <b>{u}/{l}</b>", unlimited: "Бе маҳдудият",
      ask_h: "🧠 Имконияти бозиро донед", team1: "Даста 1", team2: "Даста 2", shot: "📷 Скриншот",
      analyze: "Таҳлил кардан", or_pick: "Ё бозиро аз хат интихоб кунед", no_matches: "Ҳоло дар хат бозиҳои наздик нест.",
      analyzed: "✓ таҳлил шуд", need_teams: "Ҳарду дастаро ворид кунед ё скриншот бор кунед",
      reading: "Скриншотро мехонам…", found: "Бозӣ ёфт шуд: {a} — {b}",
      draw: "Мусовӣ", loading: "ИИ бозиро таҳлил мекунад…", loading_sub: "Шакл, вохӯриҳои шахсӣ, хабарҳо ва хат. То як дақиқа.",
      pick: "🎯 Пешгӯии ИИ", verdict: "🎯 Хулосаи ИИ", confidence: "Боварӣ:",
      no_line: "Бозӣ дар хати букмекерҳо нест — таҳлил бе коэффисиентҳо.",
      p_ai: "📊 Имконият аз рӯи ИИ", p_market: "🏦 Имконият аз рӯи коэффисиентҳо",
      summary: "📋 Мухтасар", factors: "🔎 Омилҳои асосӣ", injuries: "🚑 Ҷароҳатҳо ва таркиб",
      motivation: "🔥 Ҳавасмандӣ", risks: "⚠️ Хатарҳо",
      an_foot: "Коэффисиентҳо дар лаҳзаи таҳлил — дар букмекер санҷед. Таҳлил аст, на кафолат. 18+",
      back_list: "‹ Ба рӯйхати бозиҳо", won: "✅ Гузашт", lost: "❌ Нагузашт", pick_locked: "🔒 Пешгӯӣ дар MAX дастрас аст",
      pk_note: "Танҳо аз рӯи бозиҳои анҷомёфта ҳисоб мекунем.", open_picks: "🔓 Кушодани пешгӯиҳо — MAX",
      upcoming: "Бозиҳои наздик", pk_wait: "ИИ пешгӯиҳо омода мекунад — каме дертар биёед.",
      ex_intro: "Экспресс аз пешгӯиҳои ИИ бо боварии «миёна» ва болотар ба бозиҳои гуногун ҷамъ мешавад, коэф аз 2 то 6. Агар як ставка нагузарад, экспресс мебозад.",
      open_ex: "🔓 Кушодани экспрессҳо — MAX", ex_wait: "Ҳоло барои экспресс пешгӯӣ кам аст — ИИ дар давоми рӯз бозиҳоро таҳлил мекунад.",
      ex_n: "Экспресс №{n}", ex_odds: "коэф {k}", hidden: "🔒 пинҳон",
      h_ai: "🧠 Пешгӯиҳои ИИ", h_ai_t: "Бозиро интихоб кунед ё ду дастаро нависед (ё скриншот) — ИИ шакл, ҷадвал, вохӯриҳо, хабарҳо, ҷароҳатҳо ва коэффисиентҳоро ҷамъ карда, имкониятро бо фоиз ва як ставкаро бо асос медиҳад.",
      h_st: "📊 Омори ростқавлона", h_st_t: "Ҳар пешгӯӣ нигоҳ дошта шуда, пас аз бозӣ бо ҳисоб санҷида мешавад. Гузариш танҳо аз рӯи бозиҳои анҷомёфта.",
      h_ex: "📈 Экспрессҳо ва пешгӯиҳои тайёр", h_ex_t: "ИИ ҳар рӯз худаш бозиҳои беҳтаринро таҳлил мекунад. Аз пешгӯиҳои беҳтарин экспрессҳо бо коэф 2–6 ҷамъ мешаванд.",
      h_lim: "🎟 Маҳдудиятҳо", h_lim_t: "Таҳлили бозиҳо — танҳо бо MAX: то 10 дар як рӯз (MAX-и озмоишӣ — 5). Бозии имрӯз таҳлилшударо дубора кушодан ройгон аст.",
      h_vk: "⚡ Вилкаҳо", h_vk_t: "Бахши алоҳида: фарқияти коэффисиентҳо дар 9 букмекери литсензиядор, танзимот ⚙️, ҳисобкунак 🧮 ва омор 📊 дар болои экрани «Вилкаҳо».",
      h_lang: "🌐 Забон", h_support: "🎧 Ба дастгирӣ нависед",
      h_note: "Хизмат таҳлил аст: ставка қабул намекунад ва бурдро кафолат намедиҳад. 18+",
    },
  };
  function tr(key, vars) {
    let s = (HL[currentLang] && HL[currentLang][key]) || HL.ru[key] || key;
    if (vars) for (const k in vars) s = s.split(`{${k}}`).join(vars[k]);
    return s;
  }
  // 2026-10-15 redesign strings (ru is the fallback for every language in tr()).
  Object.assign(HL.ru, {
    nav_home: "Главная", nav_ai: "Прогнозы", nav_express: "Экспрессы",
    hp_top: "🔥 Прогноз дня", hp_open: "Смотреть разбор →", hp_wins: "Победит <b>{t}</b> · {p}%",
    hp_bet: "Ставка ИИ: <b>{l}</b> @ <b>{o}</b>", hp_bet_lock: "🔒 Ставка ИИ — в MAX",
    hp_none: "ИИ готовит прогнозы на ближайшие матчи — загляните чуть позже.",
    hp_yday: "Вчера <b>{w} из {n}</b> ✅", hp_total: "Всего <b>{p}%</b> · {n} матчей", hp_stats: "Подробнее",
    q_ai: "Прогнозы ИИ", q_ai_s: "Разбор любого матча", q_ex: "Экспрессы", q_ex_s: "Готовые на сегодня",
    q_pk: "Мои прогнозы", q_pk_s: "Уверенные ставки дня", q_st: "Статистика", q_st_s: "Что зашло",
    only_sure: "Только уверенные", top_day: "Главные матчи", all_matches: "Все матчи", ml_skip: "лучше пропустить", sec_more: "Подробнее",
    max_what: "Что даёт MAX", max_0: "<b>10 разборов матчей в день</b> (в бесплатном пробном MAX — 5)", max_1: "Ставка ИИ и уверенность в каждом разборе", max_2: "Экспрессы каждый день",
    max_3: "Финальный разбор за час до матча", max_4: "Готовые уверенные прогнозы дня", save50: "−50%",
    ob_next: "Дальше", ob_go: "Начать",
    ob1_t: "ИИ разбирает матчи", ob1_s: "Форма, травмы, составы, мотивация и линия — по каждому матчу, с цифрами.",
    ob2_t: "Смотрите итог сверху", ob2_s: "Кто победит и с какой вероятностью. 🟢 уверенно · 🟡 средне · ⛔ лучше пропустить.",
    ob3_t: "Честная статистика", ob3_s: "Ваши прогнозы и статистика всех прогнозов — что зашло, а что нет.",
  });
  Object.assign(HL.en, {
    nav_home: "Home", nav_ai: "Forecasts", nav_express: "Accas",
    hp_top: "🔥 Pick of the day", hp_open: "Open analysis →", hp_wins: "<b>{t}</b> wins · {p}%",
    hp_bet: "AI bet: <b>{l}</b> @ <b>{o}</b>", hp_bet_lock: "🔒 AI bet — in MAX",
    hp_none: "The AI is preparing forecasts for upcoming matches — check back soon.",
    hp_yday: "Yesterday <b>{w} of {n}</b> ✅", hp_total: "Overall <b>{p}%</b> · {n} matches", hp_stats: "Details",
    q_ai: "AI forecasts", q_ai_s: "Analyse any match", q_ex: "Accumulators", q_ex_s: "Ready for today",
    q_pk: "Ready picks", q_pk_s: "Confident bets of the day", q_st: "Statistics", q_st_s: "What won",
    only_sure: "Confident only", top_day: "Top matches", all_matches: "All matches", ml_skip: "better skip", sec_more: "Details",
    max_what: "What MAX gives", max_0: "<b>10 match analyses a day</b> (free trial MAX — 5)", max_1: "AI bet and confidence in every analysis", max_2: "Accumulators every day",
    max_3: "Final analysis an hour before kick-off", max_4: "Ready confident picks of the day", save50: "−50%",
    ob_next: "Next", ob_go: "Start",
    ob1_t: "AI analyses matches", ob1_s: "Form, injuries, lineups, motivation and the line — for every match, with numbers.",
    ob2_t: "The verdict is on top", ob2_s: "Who wins and how likely. 🟢 confident · 🟡 medium · ⛔ better skip.",
    ob3_t: "Honest statistics", ob3_s: "Ready picks of the day and stats of every forecast — what won and what didn't.",
  });
  const CONF_DOT = { "очень высокая": "🟢", "высокая": "🟢", "средняя": "🟡", "низкая": "🟠", "очень низкая": "🟠" };

  const CONF_KEY = { "очень низкая": "conf_vlow", "низкая": "conf_low", "средняя": "conf_mid", "высокая": "conf_high", "очень высокая": "conf_vhigh" };
  const CONF_LEVEL = { "очень низкая": 1, "низкая": 2, "средняя": 3, "высокая": 4, "очень высокая": 5 };

  // Back button target: vilki settings live inside the Вилки section, everything else under home.
  const PARENT = { settings: "vilki" };
  let homeCache = null;
  const MATCH_INDEX = {};  // id -> match card data, for the analysis loading header

  function applyNavLabels() {
    const sub = document.querySelector(".brand-text small");
    if (sub) sub.textContent = tr("brand_sub");
    const labels = { home: tr("nav_home"), ai: tr("nav_ai"), express: tr("nav_express"), support: tr("nav_support"), sub: "MAX" };
    document.querySelectorAll(".bn-item").forEach((b) => {
      const span = b.querySelector("span:last-child");
      if (span && labels[b.dataset.go]) span.textContent = labels[b.dataset.go];
    });
  }

  function updateScreenHead(tab) {
    const head = document.getElementById("screen-head");
    if (!head) return;
    head.hidden = tab === "home";
    const title = document.getElementById("screen-title");
    if (title) title.textContent = tr("t_" + tab);
    // Вилки is its own section: settings, calculator and vilki stats live in its header.
    const actions = document.getElementById("screen-actions");
    if (actions) {
      actions.innerHTML = tab === "vilki"
        ? `<button type="button" class="sa-btn" data-act="settings">⚙️</button><button type="button" class="sa-btn" data-act="calc">🧮</button><button type="button" class="sa-btn" data-act="vstats">📊</button>`
        : "";
      actions.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => go(b.dataset.act)));
    }
    document.querySelectorAll(".bn-item").forEach((b) => b.classList.toggle("active", b.dataset.go === tab));
    applyNavLabels();
  }

  function go(tab) {
    hapticPattern("sel");
    if (tab === "support") return openSupport();
    if (tab === "vstats") return openStats();
    if (tab === "calc") return openCalc();
    // owner 2026-11-12: match search/analysis is MAX-only -- without access, sell MAX instead
    if (tab === "ai" && homeCache && !homeCache.has_access && !homeCache.is_admin) {
      toast(tr("ai_buy"));
      tab = "sub";
    }
    switchTab(tab);
    window.scrollTo(0, 0);
  }

  // Support = a direct DM with an admin (their @username comes from /api/home).
  // «Поддержка» = a small menu: contact a manager, or replay the tutorial (owner 2026-10-24).
  function openSupport() {
    const ov = document.createElement("div");
    ov.className = "onb";
    ov.innerHTML = `<div class="onb-card"><div class="onb-emoji">🎧</div><div class="onb-t">Поддержка</div>
      <button type="button" class="pro-buy onb-btn" data-a="faq">❓ Частые вопросы</button>
      <button type="button" class="btn-ghost wide" data-a="mgr" style="margin-top:10px">💬 Связаться с менеджером</button>
      <button type="button" class="btn-ghost wide" data-a="tour" style="margin-top:10px">🎓 Пройти обучение заново</button>
      <button type="button" class="btn-ghost wide" data-a="x" style="margin-top:10px">Закрыть</button></div>`;
    ov.addEventListener("click", (e) => {
      const a = e.target.closest("[data-a]");
      if (!a && e.target !== ov) return;
      ov.remove();
      if (a && a.dataset.a === "faq") switchTab("help");
      if (a && a.dataset.a === "mgr") contactManager();
      if (a && a.dataset.a === "tour") { switchTab("home"); setTimeout(() => startTour(true), 900); }
    });
    document.body.appendChild(ov);
  }

  function contactManager() {
    const admin = homeCache && homeCache.support_username;
    const u = admin || (homeCache && homeCache.bot_username) || "";
    if (u && tg && tg.openTelegramLink) tg.openTelegramLink(`https://t.me/${u}`);
    else if (u) window.open(`https://t.me/${u}`, "_blank");
    else toast(tr("support_na"));
  }

  function hitBadge(h) {
    if (!h) return "";
    if (h.total < h.min_total) return `<span class="hb-badge">${tr("hb_collect", { n: h.total, m: h.min_total })}</span>`;
    return `<span class="hb-badge">${tr("hb_rate", { p: Math.round((h.wins / h.total) * 100), n: h.total })}</span>`;
  }

  const ICONS = {
    home: '<path d="M4 11.2 12 4.5l8 6.7"/><path d="M6 9.8V19a1 1 0 0 0 1 1h3.5v-5.2h3V20H17a1 1 0 0 0 1-1V9.8"/>',
    brain: '<path d="M9 4.5a2.5 2.5 0 0 0-2.5 2.5v.2A2.5 2.5 0 0 0 5 9.5v1A2.5 2.5 0 0 0 6.5 13a2.5 2.5 0 0 0 2.5 2.5M9 4.5a2.5 2.5 0 0 1 2.5 2.5v9A2.5 2.5 0 0 1 9 18.5M9 4.5V18.5M9 8h2.5M9 12H6M9 15.5H6.5"/><path d="M15 4.5a2.5 2.5 0 0 1 2.5 2.5v.2A2.5 2.5 0 0 1 19 9.5v1a2.5 2.5 0 0 1-1.5 2.5 2.5 2.5 0 0 1-2.5 2.5M15 4.5a2.5 2.5 0 0 0-2.5 2.5v9a2.5 2.5 0 0 0 2.5 2.5M15 4.5V18.5M15 8h-2.5M15 12h3M15 15.5h2.5"/>',
    trending: '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 6h6v6"/>',
    target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4.2"/><circle cx="12" cy="12" r="0.6" fill="currentColor"/>',
    bolt: '<path d="M12.5 3 5 14h6l-1 7 8-11h-6l0.5-7z" stroke-linejoin="round"/>',
    trophy: '<path d="M7 4h10v4a5 5 0 0 1-10 0V4z"/><path d="M7 5H4.5A1.5 1.5 0 0 0 3 6.5v1A3.5 3.5 0 0 0 6.5 11H7"/><path d="M17 5h2.5A1.5 1.5 0 0 1 21 6.5v1A3.5 3.5 0 0 1 17.5 11H17"/><path d="M12 13v3.5"/><path d="M8.5 20.5h7"/><path d="M9.5 16.8c0 1.8 1 2.9 2.5 2.9s2.5-1.1 2.5-2.9"/>',
    wrench: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5l-6 6a1.8 1.8 0 0 0 2.5 2.5l6-6a4 4 0 0 0 5-5.4l-2.8 2.8-2.1-2.1 2.8-2.8z"/>',
    headset: '<path d="M4 13v-1a8 8 0 0 1 16 0v1"/><rect x="3" y="13" width="4" height="6" rx="1.5"/><rect x="17" y="13" width="4" height="6" rx="1.5"/><path d="M19 19v.5A2.5 2.5 0 0 1 16.5 22H13"/>',
    gem: '<path d="M4.5 9 8 4h8l3.5 5L12 20.5 4.5 9z"/><path d="M4.5 9h15M8 4l1.8 5-1.8 0L8 4zM16 4l-1.8 5 1.8 0L16 4zM9.8 9 12 20.5 14.2 9"/>',
    chip: '<rect x="4" y="4" width="16" height="16" rx="2.5"/><path d="M9 4v2.3M15 4v2.3M9 17.7V20M15 17.7V20M4 9h2.3M4 15h2.3M17.7 9H20M17.7 15H20"/><rect x="8.3" y="8.3" width="7.4" height="7.4" rx="1"/>',
    football: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.6 15.1 9.9 13.9 13.6H10.1L8.9 9.9 12 7.6Z"/><path d="M12 7.6V4.6M15.1 9.9l2.9-1M13.9 13.6l1.8 2.6M10.1 13.6l-1.8 2.6M8.9 9.9l-2.9-1"/>',
    hockey: '<path d="M5 3.5l6.5 12.5h5.5"/><path d="M19 3.5 12.5 16H7"/><ellipse cx="12" cy="19.6" rx="3.4" ry="1.3" fill="currentColor"/>',
    basketball: '<circle cx="12" cy="12" r="8.5"/><path d="M3.8 12h16.4M12 3.5v17M6 5.3c2.4 2.6 2.4 11.8 0 13.4M18 5.3c-2.4 2.6-2.4 11.8 0 13.4"/>',
    tennis: '<ellipse cx="9.5" cy="8.5" rx="5.5" ry="6.8"/><path d="M7 14.3 9.5 16.6 12 14.3"/><path d="M9.5 16.6 13.6 22.2"/>',
    gamepad: '<path d="M4.8 9.6c0-2.1 1.7-3.3 4-3.3h6.4c2.3 0 4 1.2 4 3.3v2.8c0 1.1-0.5 2.1-1.4 2.6l-0.9 3.9c-0.3 1.2-1.8 1.6-2.6 0.7L12.7 17h-1.4l-1.6 1.9c-0.8 0.9-2.3 0.5-2.6-0.7l-0.9-3.9C5.3 13.7 4.8 12.7 4.8 11.6Z"/><path d="M8 10.4v2.4M6.8 11.6h2.4"/><circle cx="16" cy="10" r="0.9" fill="currentColor"/><circle cx="16" cy="13" r="0.9" fill="currentColor"/>',
    table_tennis: '<ellipse cx="8" cy="9" rx="5.2" ry="6.2"/><path d="M8 15.2v4.3"/><circle cx="17.5" cy="7" r="2" fill="currentColor"/>',
    volleyball: '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.6c2.5 2.4 2.5 6.4 0 8.4-2.5 2-2.5 6 0 8.4"/><path d="M4.3 9.3c3.3-1.5 11.3-0.9 15.5 1.3"/><path d="M4.3 14.7c3.3 1.5 11.3 0.9 15.5-1.3"/>',
    fist: '<path d="M8 11V7.3a1.7 1.7 0 0 1 3.3 0M11.3 11V6.7a1.7 1.7 0 0 1 3.4 0M14.7 11V7.3a1.7 1.7 0 0 1 3.3 0V14a5.5 5.5 0 0 1-5.5 5.5h-2A5.5 5.5 0 0 1 5 14v-2a1.7 1.7 0 0 1 3-1.1"/>',
    glove: '<path d="M7.2 11.8V7.8a4.8 4.8 0 0 1 9.6 0v4"/><path d="M7.2 11.8c-1.5-1-3.1.2-2.6 1.9.5 1.4 1.8 2 2.9 1.6"/><path d="M16.8 11.8v3.6c0 2.8-2.3 5-5 5h-1c-2.6 0-4.4-1.6-5.2-3.8l-1-2.7"/><path d="M7.2 11.8h9.6"/>',
    cards: '<rect x="3" y="6" width="12" height="15" rx="2" transform="rotate(-8 3 6)"/><rect x="9" y="4" width="12" height="15" rx="2"/>',
  };
  const SPORT_ICON_NAME = { football: "football", hockey: "hockey", basketball: "basketball", tennis: "tennis",
    esports: "gamepad", table_tennis: "table_tennis", volleyball: "volleyball", combat: "glove" };
  function sportIcon(key, size) { return icon(SPORT_ICON_NAME[key] || "trophy", size || 15); }
  function icon(name, size) {
    const s = size || 22;
    return `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`;
  }

  // Live animation over the MAX cards (owner 2026-12-08, same vibe as the «Статистика»
  // tile): «Готовые прогнозы» draws a rising chart, «ИИ-Прогнозы» fires a neural net.
  function proArtFx(art) {
    if (art === "picks") {
      // ready forecasts = a stack of bet slips that slide in and get a green ✓ (owner 2026-12-08:
      // "не как статистика, но в том же стиле")
      const rows = [["1.85", 64, 40], ["2.10", 52, 46], ["1.67", 70, 34]].map(([odds, w1, w2], i) => {
        const y = 6 + i * 32;
        return `<g class="fx-slip" style="animation-delay:${i * 0.45}s">
          <rect class="fx-slip-bg" x="0" y="${y}" width="196" height="26" rx="8"/>
          <rect class="fx-slip-t" x="10" y="${y + 7}" width="${w1}" height="5" rx="2.5"/>
          <rect class="fx-slip-s" x="10" y="${y + 15}" width="${w2}" height="4" rx="2"/>
          <text class="fx-slip-odds" x="150" y="${y + 17.5}" text-anchor="end">${odds}</text>
          <g class="fx-check" style="animation-delay:${0.35 + i * 0.45}s"><circle cx="176" cy="${y + 13}" r="8"/><path d="M172 ${y + 13} l3 3 l5 -6"/></g>
        </g>`;
      }).join("");
      return `<svg class="fx fx-slips" viewBox="0 0 200 102" preserveAspectRatio="xMaxYMid meet" aria-hidden="true">${rows}</svg>`;
    }
    if (art === "ai") {
      const n = [[20, 50], [70, 18], [70, 82], [125, 40], [125, 70], [175, 12], [180, 55], [230, 30], [235, 78], [280, 50]];
      const e = [[0, 1], [0, 2], [1, 3], [2, 4], [1, 5], [3, 5], [3, 6], [4, 6], [4, 8], [5, 7], [6, 7], [6, 8], [7, 9], [8, 9], [2, 3]];
      const edges = e.map(([a, b], i) => `<line class="fx-edge" x1="${n[a][0]}" y1="${n[a][1]}" x2="${n[b][0]}" y2="${n[b][1]}" pathLength="100" style="animation-delay:${(i * 0.27) % 3}s"/>`).join("");
      const nodes = n.map((p, i) => `<circle class="fx-node" cx="${p[0]}" cy="${p[1]}" r="${i === 9 ? 5 : 3.5}" style="animation-delay:${(i * 0.31) % 3}s"/>`).join("");
      const base = e.map(([a, b]) => `<line class="fx-base" x1="${n[a][0]}" y1="${n[a][1]}" x2="${n[b][0]}" y2="${n[b][1]}"/>`).join("");
      return `<svg class="fx fx-ai" viewBox="-10 -10 320 116" preserveAspectRatio="xMidYMid meet" aria-hidden="true"><g class="sc-grid"><line x1="0" y1="24" x2="300" y2="24"/><line x1="0" y1="48" x2="300" y2="48"/><line x1="0" y1="72" x2="300" y2="72"/></g>${base}${edges}${nodes}</svg>`;
    }
    return "";
  }

  function proCard(key, iconName, title, badge, chips, art, locked) {
    // Locked (no subscription) -> the card opens the in-app payment screen directly.
    return `<button type="button" class="pro-card" data-go="${locked && key !== "ai" ? "sub" : key}">
      <div class="pro-head"><span class="pro-icon">${icon(iconName)}</span><span class="pro-title">${esc(title)}</span>${badge}${locked ? '<span class="hb-lock">🔒 MAX</span>' : ""}</div>
      <div class="pro-art art-${art}">
        ${proArtFx(art)}
        <div class="pro-chips">${chips.map((c) => `<span class="pro-chip">${esc(c)}</span>`).join("")}</div>
      </div>
    </button>`;
  }

  // Home: the original tiles + MAX cards layout (owner 2026-10-15 preferred it over the redesign).
  async function renderHome() {
    let h = homeCache;
    try {
      h = await api("/api/home");
      homeCache = h;
    } catch (e) {
      if (!h) throw e;
    }
    const locked = !h.has_access;
    const quota = h.ai_quota.limit == null ? "" : h.ai_quota.limit === 0 ? " · в MAX" : ` · ${h.ai_quota.used}/${h.ai_quota.limit}`;
    content.innerHTML = `
      <section class="home">
        <div class="ticker" id="home-ticker" hidden><div class="ticker-track" id="ticker-track"></div></div>
        <div class="home-row">
          <h2 class="home-welcome">${tr("welcome")}</h2>
        </div>
        ${matchOfDay(h.top_pick, locked)}
        ${h.trial_days_left ? `<div class="trial-banner">🎁 ${tr("trial_on", { n: h.trial_days_left })}</div>` : ""}
        ${channelBonusCard(h.channel_bonus)}
        ${locked && h.today_analyses ? `<button type="button" class="lock-banner" data-go="sub">
          <span class="lb-ico">🔒</span><span class="lb-txt">За сутки ИИ разобрал <b>${h.today_analyses}</b> матчей${h.yesterday && h.yesterday.total ? ` · вчера угадал <b>${h.yesterday.wins} из ${h.yesterday.total}</b>` : ""}<small>Все разборы и ставки ИИ — в MAX</small></span><span class="lb-go">MAX →</span></button>` : ""}
        ${yesterdayFeed(h.yesterday)}
        <div id="win-carousel"></div>
        <h2 class="home-pro">${tr("max_access")}${locked ? ` <button type="button" class="pro-buy" data-go="sub">${tr("buy")}</button>` : ""}</h2>
        ${proCard("ai", "brain", tr("t_ai"), hitBadge(h.hit_rate), [tr("c_ai1") + (locked ? "" : quota), tr("c_ai2"), tr("c_ai3")], "ai", locked)}
        ${proCard("picks", "target", tr("t_picks"), `<span class="hb-badge hb-hot">${tr("hot")}</span>`, [tr("c_pk1") + (h.picks_count ? ` · ${h.picks_count}` : ""), tr("c_pk2"), tr("c_pk3")], "picks", locked)}
        <div class="tiles tiles-grid ${h.is_admin ? "tiles-2" : "tiles-1"}" id="home-tiles">
          <button type="button" class="tile art-t-stats" data-go="aistats">${statsChart()}<span class="tile-label">${tr("tile_stats")}${h.hit_rate && h.hit_rate.total >= h.hit_rate.min_total ? ` · <b class="st-pct">${Math.round((h.hit_rate.wins / h.hit_rate.total) * 100)}%</b>` : ""}</span></button>
          ${h.is_admin ? `<button type="button" class="tile art-t-admin" data-go="admin"><span class="tile-emoji">${icon("wrench", 34)}</span><span class="tile-label">${tr("tile_admin")}</span></button>` : ""}
        </div>
        <p class="home-note">${tr("note")}</p>
      </section>`;
    content.querySelectorAll("[data-go]").forEach((el) => el.addEventListener("click", () => go(el.dataset.go)));
    bindChannelBonus(h.channel_bonus);
    loadTicker();
    loadShowcase();
    // a tick per yesterday win, once per app open -- «вчера угадал» you can feel
    startMotdTimer();
    if (h.yesterday && h.yesterday.wins && !window.__winsFelt) { window.__winsFelt = 1; setTimeout(() => hapticPattern("cascade", h.yesterday.wins), 500); setTimeout(() => confettiBurst(), 450); }
  }

  // «Подпишись на канал — +1 день MAX» (owner 2026-10-31): once per user, membership
  // is checked by the bot server-side.
  function channelBonusCard(cb) {
    if (!cb || cb.claimed || !cb.username) return "";
    return `<div class="ch-bonus"><div class="ch-bonus-t">📣 Подпишись на канал МАТЧ РАДАР — <b>+${cb.days} день MAX</b> бесплатно</div>
      <div class="ch-bonus-b"><button type="button" class="pro-buy" id="ch-sub">Подписаться</button>
      <button type="button" class="btn-ghost" id="ch-claim">Я подписался</button></div></div>`;
  }

  function bindChannelBonus(cb) {
    const sub = document.getElementById("ch-sub");
    const claim = document.getElementById("ch-claim");
    if (!sub || !claim) return;
    sub.addEventListener("click", () => {
      haptic("light");
      const url = `https://t.me/${cb.username}`;
      if (tg && tg.openTelegramLink) tg.openTelegramLink(url); else window.open(url, "_blank");
    });
    claim.addEventListener("click", async () => {
      claim.disabled = true;
      try {
        await api("/api/channel/bonus", { method: "POST" });
        hapticNotify("success");
        toast(`🎁 +${cb.days} день MAX начислен!`);
        homeCache = null;
        renderHome();
      } catch (e) {
        toast(e.message || "Ошибка");
        claim.disabled = false;
      }
    });
  }

  // Admin panel: Telegram @username / name instead of a bare chat id (owner 2026-11-06).
  // «Статистика» tile (owner 2026-12-08): a live-looking rising chart instead of the trophy.
  function statsChart() {
    const pts = [[0, 62], [30, 54], [60, 58], [90, 42], [120, 47], [150, 30], [180, 34], [210, 18], [240, 22], [270, 8]];
    const line = pts.map((p, i) => (i ? "L" : "M") + p[0] + " " + p[1]).join(" ");
    const area = `${line} L270 80 L0 80 Z`;
    const bars = [16, 24, 20, 30, 26, 38, 34, 46, 42, 54]
      .map((hgt, i) => `<rect class="sc-bar" x="${i * 27 + 4}" y="${80 - hgt}" width="14" height="${hgt}" rx="3" style="animation-delay:${i * 0.08}s"/>`).join("");
    return `<svg class="stats-chart" viewBox="0 0 270 80" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id="scArea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#c77dff" stop-opacity=".55"/><stop offset="1" stop-color="#c77dff" stop-opacity="0"/></linearGradient></defs>
      <g class="sc-grid"><line x1="0" y1="20" x2="270" y2="20"/><line x1="0" y1="40" x2="270" y2="40"/><line x1="0" y1="60" x2="270" y2="60"/></g>
      ${bars}
      <path class="sc-area" d="${area}" fill="url(#scArea)"/>
      <path class="sc-line" d="${line}" pathLength="100"/>
    </svg><i class="sc-dot"></i>`;
  }

  function whoName(u) {
    const letter = esc(((u.name || "?").replace(/^@/, "")[0] || "?").toUpperCase());
    const ava = u.ava ? `<span class="adm-ava"><i>${letter}</i><img src="${esc(u.ava)}" alt="" onerror="this.remove()"></span>` : "";
    return ava + (u.name ? `<b>${esc(u.name)}</b> <span class="admin-id">${u.chat_id}</span>` : String(u.chat_id));
  }

  // «Вчера ИИ угадал» (owner 2026-10-23): yesterday's real hits -- match, AI bet, score.
  function yesterdayFeed(y) {
    if (!y || !y.feed || !y.feed.length) return "";
    return `<div class="yd-feed"><div class="yd-h">✅ Вчера ИИ угадал <span>${y.wins} из ${y.total}</span></div>
      ${y.feed.map((p, i) => `<div class="yd-row" style="animation-delay:${0.1 + i * 0.12}s"><i class="yd-ok">✓</i><span class="yd-teams">${SPORT_EMOJI[p.sport] || "🏆"} ${teamsLine(p)}</span>
        <span class="yd-sub">${p.kind === "winner" ? "🏁 " : "🎯 "}${esc(p.label || "")}${p.odds ? ` @ ${Number(p.odds).toFixed(2)}` : ""} · счёт <b>${esc(p.score || "")}</b></span></div>`).join("")}</div>`;
  }

  // First launch: 3 short slides "what the app does" (per-viewer, localStorage).
  // «Прогнозы ИИ, которые зашли» (owner 2026-10-24): the bot's own verified wins -- a
  // full-screen intro on the first launch, a swipeable carousel on home afterwards.
  function winCoupon(w, mini) {
    return `<div class="wc ${mini ? "wc-mini" : ""}"><div class="wc-top"><span>${SPORT_EMOJI[w.sport] || "🏆"} ${esc(w.league)} · ${esc(w.date)}</span><span class="wc-ok">✅${mini ? "" : " ЗАШЛО"}</span></div>
      <div class="wc-teams">${esc(w.team_a)} — ${esc(w.team_b)}</div>
      <div class="wc-bet">${mini ? "" : "Прогноз ИИ: "}<b>${esc(w.label)}</b> @ <b>${Number(w.odds).toFixed(2)}</b></div>
      <div class="wc-row"><span class="wc-score">${esc(w.score || "")}</span><span class="wc-money"><i>кэф</i> <span>${Number(w.odds).toFixed(2)}</span></span></div></div>`;
  }

  // «Поделиться выигрышем» (owner 2026-10-24): coupon screenshot + consent -> the AI reads
  // it, an admin approves it in the bot -> +3 analyses and the win shows in the showcase.
  function openShareWin() {
    haptic("light");
    const ov = document.createElement("div");
    ov.className = "onb";
    ov.innerHTML = `<div class="onb-card sw-card"><div class="onb-emoji">📸</div>
      <div class="onb-t">Поделитесь выигрышем</div>
      <div class="onb-s">Загрузите скриншот выигрышного купона. Мы проверим его, покажем в витрине и <b>опубликуем скриншот в нашем канале</b> (без вашего имени). Если не хотите показывать баланс или номер купона — закройте их на скриншоте. За одобренный выигрыш — <b>+3 разбора</b>.</div>
      <label class="sw-file"><input type="file" accept="image/*" id="sw-file" hidden><span id="sw-fname">🖼 Выбрать скриншот</span></label>
      <label class="sw-consent"><input type="checkbox" id="sw-consent"> Я согласен(на), что мой выигрыш и скриншот купона будут опубликованы в канале МАТЧ РАДАР</label>
      <button type="button" class="pro-buy onb-btn" id="sw-send">Отправить на проверку</button>
      <button type="button" class="btn-ghost wide" id="sw-close">Отмена</button></div>`;
    document.body.appendChild(ov);
    let file = null;
    ov.querySelector("#sw-file").addEventListener("change", (e) => {
      file = e.target.files && e.target.files[0];
      if (file) ov.querySelector("#sw-fname").textContent = "✅ " + file.name;
    });
    ov.querySelector("#sw-close").addEventListener("click", () => ov.remove());
    ov.querySelector("#sw-send").addEventListener("click", async (e) => {
      if (!file) return toast("Выберите скриншот купона");
      if (!ov.querySelector("#sw-consent").checked) return toast("Отметьте согласие на публикацию");
      const btn = e.target;
      btn.disabled = true;
      btn.textContent = "⏳ ИИ читает купон…";
      try {
        const image = await imageToJpegBase64(file);
        const r = await api("/api/wins/upload", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image, media_type: "image/jpeg", consent: true, consent_channel: true }) });
        ov.remove();
        toast(`Отправлено на проверку ✅ Совпало с матчами бота: ${r.matched} из ${r.legs}`);
      } catch (err) {
        toast(err.message);
        btn.disabled = false;
        btn.textContent = "Отправить на проверку";
      }
    });
  }

  // Guided tour (owner 2026-10-24): on the first launch everything is dimmed and blurred
  // except the element being explained; «Далее» moves on, «Поздравляем» at the end.
  // Replayable from «Поддержка → Пройти обучение заново».
  const TOUR = [
    { sel: ".pro-card[data-go=\"ai\"]", t: "🧠 ИИ-прогнозы", s: "Выберите любой матч — ИИ соберёт форму, травмы, составы, судью и линию букмекера и даст прогноз со ставкой." },
    { sel: ".bn-item[data-go=\"ai\"]", t: "📋 Все матчи здесь", s: "Футбол, хоккей, баскетбол, теннис, киберспорт и бои. Сверху — главные матчи дня, ✓ — уже разобранные." },
    { sel: ".pro-card[data-go=\"picks\"]", t: "🎯 Мои прогнозы", s: "Здесь хранятся матчи, которые вы разобрали: удобно вернуться к прогнозу перед игрой." },
    { sel: ".tile[data-go=\"aistats\"]", t: "🏆 Честная статистика", s: "Все прогнозы ИИ — и те, что зашли, и те, что нет. Плюс выигрыши за последние дни." },
    { sel: "#share-win", t: "📸 Поделитесь выигрышем", s: "Выиграли по прогнозу? Загрузите купон — после проверки получите +3 разбора." },
    { sel: ".bn-item[data-go=\"sub\"]", t: "💎 MAX", s: "10 разборов в день, ставка ИИ и уверенность, подробный разбор за 60 минут до матча." },
    { sel: ".bn-item[data-go=\"support\"]", t: "🎧 Поддержка", s: "Связь с менеджером. И здесь же можно пройти это обучение заново." },
  ];
  function tourDone() {
    try { return localStorage.getItem("tour_v1") === "1"; } catch (e) { return true; }
  }
  function startTour(force) {
    if (!force && tourDone()) return;
    if (document.getElementById("tour")) return;
    const steps = TOUR.filter((x) => document.querySelector(x.sel));
    let i = 0;
    const root = document.createElement("div");
    root.id = "tour";
    document.body.appendChild(root);
    const finish = (congrats) => {
      removeEventListener("scroll", relay, true);
      removeEventListener("resize", relay);
      try { localStorage.setItem("tour_v1", "1"); localStorage.setItem("onboarded_v1", "1"); } catch (e) { /* ignore */ }
      root.remove();
      if (!congrats) return;
      const ov = document.createElement("div");
      ov.className = "onb";
      ov.innerHTML = `<div class="onb-card"><div class="onb-emoji">🎉</div><div class="onb-t">Поздравляем!</div>
        <div class="onb-s">Вы прошли обучение. Выберите матч — ИИ разберёт его за вас. Удачи! 🍀</div>
        <button type="button" class="pro-buy onb-btn">Начать</button></div>`;
      ov.querySelector("button").addEventListener("click", () => { ov.remove(); go("ai"); });
      document.body.appendChild(ov);
    };
    const draw = () => {
      const st = steps[i];
      const el = st && document.querySelector(st.sel);
      if (!el) return finish(true);
      el.scrollIntoView({ block: "center" });
      const place = () => {
        if (!root.isConnected || steps[i] !== st) return;
        const r = el.getBoundingClientRect(), pad = 8;
        const x = Math.max(0, r.left - pad), y = Math.max(0, r.top - pad);
        const w = Math.min(innerWidth - x, r.width + pad * 2), h = r.height + pad * 2;
        const below = y + h + 190 < innerHeight;
        root.innerHTML = `
          <div class="tr-dim" style="left:0;top:0;width:100%;height:${y}px"></div>
          <div class="tr-dim" style="left:0;top:${y + h}px;width:100%;bottom:0"></div>
          <div class="tr-dim" style="left:0;top:${y}px;width:${x}px;height:${h}px"></div>
          <div class="tr-dim" style="left:${x + w}px;top:${y}px;right:0;height:${h}px"></div>
          <div class="tr-ring" style="left:${x}px;top:${y}px;width:${w}px;height:${h}px"></div>
          <div class="tr-tip" style="${below ? `top:${y + h + 12}px` : `bottom:${innerHeight - y + 12}px`}">
            <div class="tr-n">${i + 1} / ${steps.length}</div><div class="tr-t">${st.t}</div><div class="tr-s">${st.s}</div>
            <div class="tr-btns"><button type="button" class="btn-ghost tr-skip">Пропустить</button>
            <button type="button" class="pro-buy tr-next">${i < steps.length - 1 ? "Далее →" : "Готово"}</button></div></div>`;
        root.querySelector(".tr-next").addEventListener("click", () => { haptic("light"); i++; if (i < steps.length) draw(); else finish(true); });
        root.querySelector(".tr-skip").addEventListener("click", () => finish(false));
      };
      // follow the element on scroll/resize -- the highlight used to stay put while
      // the page moved under it (owner 2026-12-11)
      let raf = 0;
      onMove = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(place); };
      setTimeout(place, 350);
    };
    let onMove = null;
    const relay = () => onMove && onMove();
    addEventListener("scroll", relay, true);
    addEventListener("resize", relay);
    draw();
  }

  // «Выигрыши пользователей» -- approved winning coupons (shown on the statistics screen).
  function userWinsBlock(d) {
    const users = (d.users || []).map((u) => `<div class="wc wc-mini wc-user"><div class="wc-top"><span>👤 Выигрыш пользователя</span><span class="wc-ok">✅</span></div>
        ${u.legs.slice(0, 2).map((l) => `<div class="wc-leg">${esc(l.team_a)} — ${esc(l.team_b)}<br><b>${esc(l.bet)}</b> @ ${l.odds}</div>`).join("")}${u.legs.length > 2 ? `<div class="wc-more">+ ещё ${u.legs.length - 2} в экспрессе</div>` : ""}
        <div class="wc-row"><span class="wc-score">кэф ${Number(u.total_odds).toFixed(2)}</span><span class="wc-money"><i>${Math.round(u.stake)} →</i> <span>${Math.round(u.payout).toLocaleString("ru-RU")} ₽</span></span></div>
        ${u.matched ? `<div class="wc-match">🤖 совпало с прогнозами бота: ${u.matched} из ${u.n}</div>` : ""}</div>`).join("");
    return users ? `<div class="wc-h">👥 Выигрыши пользователей</div><div class="wc-scroll">${users}</div>` : "";
  }

  async function loadShowcase() {
    let d;
    try { d = await api("/api/showcase"); } catch (e) { return startTour(false); }
    const box = document.getElementById("win-carousel");
    const pct = d.hit && d.hit.total ? Math.round(d.hit.wins / d.hit.total * 100) : null;
    // AI wins (2026-10-24) and user wins (2026-11-12) carousels live on the statistics screen now
    if (box) {
      box.insertAdjacentHTML("beforeend", `<button type="button" class="share-win" id="share-win">📸 Поделиться выигрышем — <b>+3 разбора</b></button>`);
      document.getElementById("share-win").addEventListener("click", openShareWin);
    }
    let seen = false;
    try { seen = localStorage.getItem("wins_intro_v1") === "1" || localStorage.getItem("onboarded_v1") === "1"; } catch (e) { seen = true; }
    if (!tourDone()) return startTour(false);  // the guided tour comes first on the very first launch
    if (seen || d.wins.length < 2 || document.getElementById("onb")) return;
    const ov = document.createElement("div");
    ov.id = "onb";
    ov.className = "onb wins-intro";
    ov.innerHTML = `<div class="wi-card"><div class="wi-h">ИИ <b>Матч Радар</b> уже угадывает</div>
      <div class="wi-s">Реальные прогнозы ИИ из бота и итоговый счёт. Всё можно проверить в статистике.</div>
      ${d.wins.slice(0, 4).map((w) => winCoupon(w, false)).join("")}
      ${pct != null ? `<div class="wi-total">📊 Всего ИИ угадал <b>${d.hit.wins} из ${d.hit.total}</b> матчей — ${pct}%</div>` : ""}
      <button type="button" class="pro-buy wi-btn">Смотреть прогнозы на сегодня →</button>
      <div class="wi-note">Прогнозы ИИ из бота, результат матчей — официальный. Прошлые результаты не гарантируют будущих. 18+</div></div>`;
    ov.querySelector(".wi-btn").addEventListener("click", () => {
      haptic("light");
      try { localStorage.setItem("wins_intro_v1", "1"); localStorage.setItem("onboarded_v1", "1"); } catch (e) { /* ignore */ }
      ov.remove();
      go("ai");
    });
    document.body.appendChild(ov);
  }

  function maybeOnboarding() {
    let seen = false;
    try { seen = localStorage.getItem("onboarded_v1") === "1"; } catch (e) { seen = true; }
    if (seen || document.getElementById("onb")) return;
    const slides = [["🧠", "ob1_t", "ob1_s"], ["🎯", "ob2_t", "ob2_s"], ["📈", "ob3_t", "ob3_s"]];
    let i = 0;
    const box = document.createElement("div");
    box.id = "onb";
    box.className = "onb";
    const draw = () => {
      const [e, t, s] = slides[i];
      box.innerHTML = `<div class="onb-card"><div class="onb-emoji">${e}</div><div class="onb-t">${tr(t)}</div>
        <div class="onb-s">${tr(s)}</div><div class="onb-dots">${slides.map((_, k) => `<i class="${k === i ? "on" : ""}"></i>`).join("")}</div>
        <button type="button" class="pro-buy onb-btn">${tr(i < slides.length - 1 ? "ob_next" : "ob_go")}</button></div>`;
      box.querySelector(".onb-btn").addEventListener("click", () => {
        haptic("light");
        if (++i < slides.length) return draw();
        try { localStorage.setItem("onboarded_v1", "1"); } catch (e) { /* ignore */ }
        box.remove();
      });
    };
    draw();
    document.body.appendChild(box);
  }

  // Running news strip on the home screen: live scores, AI favourites, headlines.
  async function loadTicker() {
    const box = document.getElementById("home-ticker");
    if (!box) return;
    try {
      const data = await api("/api/ticker");
      if (!data.items || !data.items.length) return;
      const row = data.items.map((i) => `<span class="tk-item tk-${i.kind}">${esc(i.text)}</span>`).join('<span class="tk-sep">•</span>');
      const track = document.getElementById("ticker-track");
      track.innerHTML = `<div class="tk-row">${row}<span class="tk-sep">•</span></div><div class="tk-row" aria-hidden="true">${row}<span class="tk-sep">•</span></div>`;
      box.hidden = false;
      const w = track.firstElementChild.scrollWidth;
      track.style.animationDuration = `${Math.max(25, w / 45)}s`;
    } catch (e) { /* ticker is decoration -- stay hidden on any error */ }
  }

  // Neon SVG charts (owner 2026-10-24, "графики для удобства"): smooth glowing line
  // with a gradient area, optional bars behind, dots and a bubble on the last value.
  let chartSeq = 0;
  function neonChart(vals, o) {
    o = o || {};
    if (!vals || vals.length < 2) return "";
    const W = 340, H = 150, P = 18, id = "nc" + (++chartSeq);
    const max = o.max != null ? o.max : Math.max(...vals), min = o.min != null ? o.min : Math.min(...vals);
    const span = max - min || 1;
    const X = (i) => P + (i * (W - 2 * P)) / (vals.length - 1);
    const Y = (v) => H - P - ((v - min) / span) * (H - 2 * P - 12);
    const pts = vals.map((v, i) => [X(i), Y(v)]);
    let d = `M${pts[0][0]},${pts[0][1]}`;
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i], cx = (x0 + x1) / 2;
      d += ` C${cx},${y0} ${cx},${y1} ${x1},${y1}`;
    }
    const area = `${d} L${pts[pts.length - 1][0]},${H - P} L${pts[0][0]},${H - P} Z`;
    const c1 = o.c1 || "#b26bff", c2 = o.c2 || "#ff5ce1";
    const bars = o.bars ? o.bars.map((b, i) => {
      const bw = Math.max(4, (W - 2 * P) / o.bars.length * 0.55), bh = (b / (Math.max(...o.bars) || 1)) * (H - 2 * P - 20);
      return `<rect x="${X(i) - bw / 2}" y="${H - P - bh}" width="${bw}" height="${bh}" rx="2" fill="url(#${id}b)"/>`;
    }).join("") : "";
    const last = pts[pts.length - 1];
    const lab = (o.labels || []);
    const ticks = lab.length ? [0, Math.floor((lab.length - 1) / 2), lab.length - 1].map((i) =>
      `<text x="${X(i)}" y="${H - 3}" text-anchor="middle" class="nc-t">${esc(lab[i])}</text>`).join("") : "";
    return `<div class="nc-card"><div class="nc-h">${o.title || ""}</div>
      <svg viewBox="0 0 ${W} ${H}" class="nc-svg" preserveAspectRatio="none">
        <defs>
          <linearGradient id="${id}g" x1="0" x2="1"><stop offset="0" stop-color="${c1}"/><stop offset="1" stop-color="${c2}"/></linearGradient>
          <linearGradient id="${id}a" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${c2}" stop-opacity=".35"/><stop offset="1" stop-color="${c1}" stop-opacity="0"/></linearGradient>
          <linearGradient id="${id}b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${c1}" stop-opacity=".55"/><stop offset="1" stop-color="${c1}" stop-opacity=".08"/></linearGradient>
          <filter id="${id}f" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
        </defs>
        ${[0.25, 0.5, 0.75].map((f) => `<line x1="${P}" x2="${W - P}" y1="${P + f * (H - 2 * P)}" y2="${P + f * (H - 2 * P)}" class="nc-grid"/>`).join("")}
        ${bars}
        <path d="${area}" fill="url(#${id}a)"/>
        <path d="${d}" fill="none" stroke="url(#${id}g)" stroke-width="3" filter="url(#${id}f)"/>
        ${pts.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="2.6" fill="#fff" opacity=".8"/>`).join("")}
        <circle cx="${last[0]}" cy="${last[1]}" r="5" fill="${c2}" filter="url(#${id}f)"/>
        <g transform="translate(${Math.min(last[0], W - 34)},${Math.max(last[1] - 16, 12)})"><rect x="-22" y="-11" width="44" height="18" rx="9" fill="${c2}"/><text x="0" y="2" text-anchor="middle" class="nc-v">${esc(String(vals[vals.length - 1]))}${o.suffix || ""}</text></g>
        ${ticks}
      </svg></div>`;
  }

  async function renderAiStats() {
    const [home, data] = await Promise.all([api("/api/home"), api("/api/ai/picks")]);
    homeCache = home;
    const h = home.hit_rate;
    const pct = h.total ? Math.round((h.wins / h.total) * 100) : null;
    let html = `<div class="st-hero">
        <div class="st-big">${h.total >= h.min_total && pct != null ? pct + "%" : "—"}</div>
        <div class="st-cap">${tr("st_cap")}</div>
        <div class="ai-sub">${h.total >= h.min_total ? tr("st_won", { w: h.wins, n: h.total }) : tr("st_wait", { m: h.min_total, n: h.total })}</div>
      </div>
      <div class="st-grid">
        <div class="st-cell"><b>${h.total}</b><span>${tr("st_played")}</span></div>
        <div class="st-cell"><b>${h.wins}</b><span>${tr("st_win")}</span></div>
        <div class="st-cell"><b>${h.total - h.wins}</b><span>${tr("st_lose")}</span></div>
      </div>${winnerStats(home.winner_rate)}<div id="st-wins"></div><div id="st-charts"></div>`;
    html += data.recent.length ? `<h3 class="sec-h">${tr("recent")}</h3>` + data.recent.map(pickCard).join("")
      : `<div class="ai-empty">${tr("st_none")}</div>`;
    content.innerHTML = html;
    try {
      api("/api/showcase").then((sc) => {
        const el = document.getElementById("st-wins");
        if (el) el.innerHTML = (sc.wins.length ? `<div class="wc-h">🔥 Прогнозы ИИ, которые зашли</div><div class="wc-scroll">${sc.wins.map((w) => winCoupon(w, true)).join("")}</div>` : "")
          + userWinsBlock(sc);
      }).catch(() => {});
      const ser = await api("/api/ai/stats_series");
      const ds = ser.days || [], lab = ds.map((x) => x.d.slice(8, 10) + "." + x.d.slice(5, 7));
      const box = document.getElementById("st-charts");
      if (box && ds.length >= 2) box.innerHTML =
        neonChart(ds.map((x) => x.cum), { title: "📈 Общий процент угаданных", suffix: "%", labels: lab, min: Math.max(0, Math.min(...ds.map((x) => x.cum)) - 15), max: 100 });
    } catch (e) { /* charts are extra */ }

  }

  function confMeter(c) {
    const n = CONF_LEVEL[c] || 2;
    return `<span class="conf conf-l${n}"><span class="conf-bars">${[1, 2, 3, 4, 5].map((i) => `<i class="${i <= n ? "on" : ""}"></i>`).join("")}</span>${esc(tr(CONF_KEY[c] || "conf_low"))}</span>`;
  }

  // Team crest: real logo when we have one, else the country flag, else a monogram
  // in a colour derived from the name (stable per team).
  function crest(name, logo, flag) {
    if (logo) return `<img class="crest" src="${esc(logoSrc(logo))}" alt="" loading="lazy" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'crest crest-mono',textContent:'${esc(monogram(name))}'}))">`;
    if (flag) return `<span class="crest crest-flag">${flag}</span>`;
    let h = 0;
    for (const ch of String(name)) h = (h * 31 + ch.charCodeAt(0)) % 360;
    return `<span class="crest crest-mono" style="background:hsl(${h},55%,42%)">${esc(monogram(name))}</span>`;
  }
  function monogram(name) {
    const w = String(name).replace(/[^\p{L}\p{N} ]/gu, "").trim().split(/\s+/).filter(Boolean);
    return ((w[0] || "?")[0] + (w.length > 1 ? w[1][0] : (w[0] || "")[1] || "")).toUpperCase();
  }
  function teamsLine(m) {
    return `${crest(m.team_a, m.team_a_logo, m.team_a_flag)}${esc(m.team_a)} — ${crest(m.team_b, m.team_b_logo, m.team_b_flag)}${esc(m.team_b)}`;
  }

  const SPORT_EMOJI = { football: "⚽", hockey: "🏒", basketball: "🏀", tennis: "🎾", esports: "🎮", table_tennis: "🏓", volleyball: "🏐", combat: "🥊" };
  let aiSport = "";
  try { aiSport = localStorage.getItem("ai_sport") || ""; } catch (e) { /* convenience only */ }
  // Esports sub-tab badges: the games' official logos (from Wikimedia Commons, served
  // from /img/games) + the full game name (owner 2026-10-17: "именно логотип").
  const GAME_META = {
    "Counter-Strike": { full: "Counter-Strike 2", logo: "img/games/cs2.png" },
    "Dota 2": { full: "Dota 2", logo: "img/games/dota2.png" },
    "LoL": { full: "League of Legends", logo: "img/games/lol.svg", wide: true },
    "Valorant": { full: "Valorant", logo: "img/games/valorant.svg" },
  };
  let aiGame = "";  // sub-discipline: esports game (CS2, Dota 2...) or combat org (UFC, Бокс...)
  const GAME_SHORT = { "Counter-Strike": "CS2", "Dota 2": "Dota 2", "LoL": "LoL", "Valorant": "Valorant",
    "Mobile Legends": "MLBB", "Rainbow Six Siege": "R6", "KoG": "HoK", "StarCraft II": "SC2" };

  let onlySure = false;
  try { onlySure = localStorage.getItem("only_sure") === "1"; } catch (e) { /* convenience only */ }
  let aiInAnalysis = false;  // inside one match's analysis -> header ‹ goes back to the list
  let analysisSeq = 0;  // the newest analysis request; an older one still polling stops
  let analysisReturnTo = null;  // which screen "‹"/"К списку" returns to (set by the opener)
  // Tournament logos next to the league name (owner 2026-10-17); emoji otherwise.
  const LEAGUE_LOGO = [["Лига Чемпионов УЕФА", "img/leagues/ucl.png"], ["Англия. Премьер-Лига", "img/leagues/epl.png"],
    ["НХЛ", "img/leagues/nhl.svg"], ["Фонбет КХЛ", "img/leagues/khl.svg"], ["КХЛ", "img/leagues/khl.svg"],
    ["Лига Конференций УЕФА", "img/leagues/uecl.png"], ["Лига конференций УЕФА", "img/leagues/uecl.png"],
    ["Испания. Примера", "img/leagues/laliga.png"], ["Италия. Серия А", "img/leagues/seriea.png"],
    ["Германия. Бундеслига", "img/leagues/bundesliga.png"], ["Россия. Премьер-Лига", "img/leagues/rpl.png"],
    ["Франция. Лига 1", "img/leagues/ligue1.png"], ["НБА", "img/leagues/nba.png"]];
  function leagueIcon(league, sport) {
    const L = String(league || "");  // whole-league match: "Испания. Примера" must not catch "Примера RFEF"
    const hit = LEAGUE_LOGO.find(([p]) => L === p || L.startsWith(p + "."));
    return hit ? `<img class="lg-logo" src="${hit[1]}" alt="">` : (SPORT_EMOJI[sport] || "🏆");
  }

  // "через 2 ч 15 мин" / "LIVE" instead of a bare date for matches within a day.
  function relTime(iso, label) {
    if (!iso) return esc(label || "");
    const min = Math.round((new Date(iso) - Date.now()) / 60000);
    if (min <= 0 && min > -150) return `<span class="live-dot">LIVE</span>`;
    if (min > 0 && min < 60) return `через ${min} мин`;
    if (min >= 60 && min < 24 * 60) return `через ${Math.floor(min / 60)} ч${min % 60 ? ` ${min % 60} мин` : ""}`;
    return esc(label || "");
  }

  function matchBtn(m, extra) {
    const v = m.verdict;
    // «✓ разобран» on every already-analysed match (owner 2026-10-17), verdict after it
    const done = m.analyzed ? `<span class="ai-done">${tr("analyzed")}</span>` : "";
    // chances as a bar under the teams, the AI's favourite highlighted (2026-10-20)
    const bar = v && (v.p1 || v.p2) ? `<span class="ml-bar"><i class="b1${v.pred === "1" ? " on" : ""}" style="width:${v.p1}%"></i>${v.x ? `<i class="bx${v.pred === "X" ? " on" : ""}" style="width:${v.x}%"></i>` : ""}<i class="b2${v.pred === "2" ? " on" : ""}" style="width:${v.p2}%"></i></span>` : "";
    const vline = v ? `<span class="ai-verdict${v.skip ? " skip" : ""}">${done}${v.skip ? "⛔" : CONF_DOT[v.confidence] || "🟡"} ${esc(v.who)} <b class="ml-pct">${v.pct}%</b>${v.skip ? ` · ${tr("ml_skip")}` : ""}</span>${bar}`
      : done ? `<span class="ai-verdict">${done}</span>` : "";
    return `<button type="button" class="ai-match${extra ? " ai-match-top" : ""}" data-id="${esc(m.id)}">${extra || ""}
        <span class="ai-teams">${teamsLine(m)}</span>
        <span class="ai-meta">🕒 ${relTime(m.start_utc, m.start_label)}</span>${vline}</button>`;
  }

  async function renderAiMatches() {
    aiInAnalysis = false;
    const hasSubTabs = aiSport === "esports" || aiSport === "combat";
    const byCountry = aiSport === "football";
    const q = aiSport ? `?sport=${encodeURIComponent(aiSport)}${(hasSubTabs || byCountry) && aiGame ? `&game=${encodeURIComponent(aiGame)}` : ""}` : "";
    const data = await api(`/api/ai/matches${q}`);
    [...(data.matches || []), ...(data.top || [])].forEach((m) => { MATCH_INDEX[m.id] = m; });
    const h = homeCache;
    const quota = h && h.ai_quota.limit != null ? tr("quota", { u: h.ai_quota.used, l: h.ai_quota.limit }) : tr("unlimited");
    let html = `<details class="ai-ask-wrap"><summary>🔎 ${tr("ask_h")}</summary><div class="ai-ask">
        <div class="ai-ask-row">
          <input id="ai-team-a" class="ai-input" placeholder="${esc(tr("team1"))}" maxlength="60" autocomplete="off">
          <span class="ai-vs">VS</span>
          <input id="ai-team-b" class="ai-input" placeholder="${esc(tr("team2"))}" maxlength="60" autocomplete="off">
        </div>
        <div class="ai-ask-btns">
          <label class="btn-ghost ai-shot">${tr("shot")}<input id="ai-shot" type="file" accept="image/*" hidden></label>
          <button type="button" class="pro-buy ai-go" id="ai-go">${tr("analyze")}</button>
        </div>
        <div class="ai-quota">${quota}</div>
      </div></details>

      <div class="sport-chips">
        <button type="button" class="sport-chip${aiSport ? "" : " on"}" data-sport="">${tr("all_sports")}</button>
        ${(data.sports || []).map((sp) => `<button type="button" class="sport-chip${aiSport === sp.key ? " on" : ""}" data-sport="${sp.key}" title="${esc(sp.name)}">${sp.emoji}</button>`).join("")}
      </div>
      ${hasSubTabs && (data.games || []).length ? `<div class="sport-chips game-chips">
        <button type="button" class="game-chip${aiGame ? "" : " on"}" data-game="">${tr("all_sports")}</button>
        ${data.games.map((g) => { const gm = GAME_META[g.name]; return `<button type="button" class="game-chip${gm ? " game-chip-x" : ""}${aiGame === g.name ? " on" : ""}" data-game="${esc(g.name)}">${gm ? `<span class="gc-ico${gm.wide ? " gc-wide" : ""}"><img src="${gm.logo}" alt=""></span><span class="gc-txt"><b>${esc(GAME_SHORT[g.name] || g.name)} <small>${g.count}</small></b><i>${esc(gm.full)}</i></span>` : `${esc(GAME_SHORT[g.name] || g.name)} <small>${g.count}</small>`}</button>`; }).join("")}
      </div>` : ""}`;
    // «Главные матчи дня» first, in every sport (owner 2026-10-17).
    if ((data.top || []).length && !(byCountry && aiGame)) {
      html += `<div class="top-day"><h3 class="sec-h">🔥 ${tr("top_day")}</h3>${data.top.map((m) =>
        matchBtn(m, `<span class="ai-lg">${leagueIcon(m.league, m.sport)} ${esc(m.league)}</span>`)).join("")}</div>`;
      if (!byCountry || aiGame) html += `<h3 class="sec-h">${tr("all_matches")}</h3>`;
    }
    // Football: country list first (like bookmaker sites), matches after a tap.
    const countryList = byCountry && !aiGame;
    if (countryList) {
      html += `<div class="country-list">${(data.games || []).map((g) => `<button type="button" class="country-row" data-game="${esc(g.name)}">
        <span class="cr-flag">${g.flag || "🏆"}</span><span class="cr-name">${esc(g.name)}</span><span class="cr-count">${g.count}</span></button>`).join("")}</div>`;
    } else if (byCountry) {
      const g = (data.games || []).find((x) => x.name === aiGame);
      html += `<button type="button" class="country-back" id="country-back">‹ ${tr("all_countries")} · ${g && g.flag ? g.flag + " " : ""}${esc(aiGame)}</button>`;
    }
    if (!countryList && !data.matches.length) html += `<div class="ai-empty">${tr("no_matches")}</div>`;
    const hasVerdicts = data.matches.some((m) => m.verdict);
    const sureOn = onlySure && hasVerdicts;  // filter only applies when its toggle is visible
    if (!countryList && hasVerdicts) {
      html += `<label class="sure-toggle"><input type="checkbox" id="only-sure"${onlySure ? " checked" : ""}><span></span>${tr("only_sure")}</label>`;
    }
    const isSure = (v) => v && !v.skip && (CONF_LEVEL[v.confidence] || 0) >= 3;
    let league = null;
    for (const m of countryList ? [] : data.matches) {
      if (sureOn && !isSure(m.verdict)) continue;
      if (m.league !== league) {
        league = m.league;
        html += `<div class="ai-league">${leagueIcon(league, m.sport)} ${esc(league)}</div>`;
      }
      html += matchBtn(m);
    }
    if (!countryList && sureOn && !data.matches.some((m) => isSure(m.verdict))) {
      html += `<div class="ai-empty">${tr("no_matches")}</div>`;
    }
    content.innerHTML = html;
    content.querySelectorAll(".country-row").forEach((b) => b.addEventListener("click", () => {
      aiGame = b.dataset.game; haptic("light"); renderAiMatches(); window.scrollTo(0, 0);
    }));
    const os = document.getElementById("only-sure");
    if (os) os.addEventListener("change", () => {
      onlySure = os.checked; haptic("light");
      try { localStorage.setItem("only_sure", onlySure ? "1" : ""); } catch (e) { /* ignore */ }
      renderAiMatches();
    });
    const cb = document.getElementById("country-back");
    if (cb) cb.addEventListener("click", () => { aiGame = ""; haptic("light"); renderAiMatches(); });
    content.querySelectorAll(".sport-chip").forEach((b) =>
      b.addEventListener("click", () => {
        aiSport = b.dataset.sport;
        aiGame = "";
        try { localStorage.setItem("ai_sport", aiSport); } catch (e) { /* ignore */ }
        haptic("light");
        renderAiMatches();
      }));
    content.querySelectorAll(".game-chip").forEach((b) =>
      b.addEventListener("click", () => {
        aiGame = b.dataset.game;
        haptic("light");
        renderAiMatches();
      }));
    content.querySelectorAll(".ai-match").forEach((b) =>
      b.addEventListener("click", () => renderAiAnalysis(`/api/ai/analysis?match_id=${encodeURIComponent(b.dataset.id)}`)));
    const ask = () => {
      const a = document.getElementById("ai-team-a").value.trim();
      const b = document.getElementById("ai-team-b").value.trim();
      if (!a || !b) return toast(tr("need_teams"));
      renderAiAnalysis(`/api/ai/analyze?team_a=${encodeURIComponent(a)}&team_b=${encodeURIComponent(b)}`);
    };
    document.getElementById("ai-go").addEventListener("click", ask);
    document.getElementById("ai-team-b").addEventListener("keydown", (e) => e.key === "Enter" && ask());
    document.getElementById("ai-shot").addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      if (file) readScreenshot(file);
    });
  }

  // Downscale to <= 1600px JPEG before upload: phone screenshots are several MB and the
  // model doesn't need more than that to read two team names.
  function imageToJpegBase64(file) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        const k = Math.min(1, 1600 / Math.max(img.width, img.height));
        const c = document.createElement("canvas");
        c.width = Math.round(img.width * k);
        c.height = Math.round(img.height * k);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(img.src);
        resolve(c.toDataURL("image/jpeg", 0.85).split(",")[1]);
      };
      img.onerror = reject;
      img.src = URL.createObjectURL(file);
    });
  }

  async function readScreenshot(file) {
    haptic("light");
    const btn = document.getElementById("ai-go");
    if (btn) { btn.disabled = true; btn.textContent = tr("reading"); }
    try {
      const image = await imageToJpegBase64(file);
      const r = await api("/api/ai/screenshot", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ image, media_type: "image/jpeg" }),
      });
      document.getElementById("ai-team-a").value = r.team_a;
      document.getElementById("ai-team-b").value = r.team_b;
      toast(tr("found", { a: r.team_a, b: r.team_b }));
      renderAiAnalysis(`/api/ai/analyze?team_a=${encodeURIComponent(r.team_a)}&team_b=${encodeURIComponent(r.team_b)}`);
    } catch (e) {
      toast(e.message);
      if (btn) { btn.disabled = false; btn.textContent = tr("analyze"); }
    }
  }

  // ---- visual pass (owner 2026-12-14): probability strip, market strip, form dots ----
  function probStrip(p, m, market) {
    if (!p) return "";
    const seg = (v, cls, label) => v > 0 ? `<i class="ps-${cls}" style="flex:${v}"><b>${v}%</b>${v >= 14 ? `<small>${esc(label)}</small>` : ""}</i>` : "";
    const strip = (q, title) => `<div class="ps-wrap"><div class="ps-title">${title}</div><div class="ps">${seg(q.p1, "a", "П1")}${seg(q.x, "x", "Х")}${seg(q.p2, "b", "П2")}</div></div>`;
    // owner 2026-12-14 «ИИ и букмекеры одинаково»: identical bars look broken -- show one
    // bar and say so; otherwise name where the AI disagrees with the line.
    const hasMk = market && market.p1;
    const gap = hasMk ? Math.max(...["p1", "x", "p2"].map((k) => Math.abs((p[k] || 0) - (market[k] || 0)))) : 0;
    let cmp = "";
    if (hasMk && gap <= 2) {
      cmp = `<div class="ps-agree">🤝 Расчёт ИИ совпал с линией букмекеров</div>`;
    } else if (hasMk) {
      const nm = { p1: m.team_a, x: "ничью", p2: m.team_b };
      const k = ["p1", "x", "p2"].reduce((a, b) => ((p[b] || 0) - (market[b] || 0) > (p[a] || 0) - (market[a] || 0) ? b : a));
      const d = (p[k] || 0) - (market[k] || 0);
      cmp = strip(market, "🏦 Букмекеры") + (d > 0 ? `<div class="ps-diff">⚡ ИИ даёт на <b>${esc(nm[k])}</b> на <b>${d}%</b> больше, чем букмекеры</div>` : "");
    }
    return `<div class="ps-block">${strip(p, hasMk && gap <= 2 ? "🤖 ИИ и 🏦 букмекеры" : "🤖 ИИ")}${cmp}
      <div class="ps-legend"><span><i class="dot ps-a"></i>${esc(m.team_a)}</span>${p.x ? `<span><i class="dot ps-x"></i>Ничья</span>` : ""}<span><i class="dot ps-b"></i>${esc(m.team_b)}</span></div></div>`;
  }
  // «Матч дня» hero on home: the AI's most confident top match with a live countdown
  function matchOfDay(t, locked) {
    if (!t) return "";
    MATCH_INDEX[t.match_id] = { id: t.match_id, ...t };
    // owner 2026-12-14: the hero must not give the answer away -- the bar is a teaser that
    // reshuffles every 3 s (motdShuffle), numbers hidden; the real verdict is in the analysis.
    const p = { p1: 40, x: t.sport === "football" ? 25 : 0, p2: 35 };
    return `<button type="button" class="motd" id="motd" data-id="${esc(t.match_id)}" data-start="${esc(t.start_utc)}">
      <div class="motd-top"><span class="motd-k">⭐ МАТЧ ДНЯ ОТ ИИ</span><span class="motd-lg">${SPORT_EMOJI[t.sport] || "🏆"} ${esc(t.league || "")}</span></div>
      <div class="motd-teams"><div class="motd-t">${crest(t.team_a, t.team_a_logo)}<span>${esc(t.team_a)}</span></div>
        <div class="motd-mid"><div class="motd-cd" id="motd-cd">—</div><small>до начала</small></div>
        <div class="motd-t">${crest(t.team_b, t.team_b_logo)}<span>${esc(t.team_b)}</span></div></div>
      <div class="motd-ps">${probStrip(p, t, null).replace('<div class="ps-title">🤖 ИИ</div>', "")}</div>
      <div class="motd-v">🔒 ИИ уже посчитал, кто победит${locked ? " — прогноз и ставка в MAX" : ""}</div>
      <div class="motd-go">Открыть разбор →</div></button>`;
  }
  function startMotdTimer() {
    const el = document.getElementById("motd");
    if (!el) return;
    const start = new Date(el.dataset.start).getTime();
    const upd = () => {
      const cd = document.getElementById("motd-cd");
      if (!cd) return clearInterval(tm);
      let s = Math.max(0, Math.floor((start - Date.now()) / 1000));
      const h = Math.floor(s / 3600), mnt = Math.floor((s % 3600) / 60), sec = s % 60;
      cd.textContent = s ? `${h ? h + ":" : ""}${String(mnt).padStart(h ? 2 : 1, "0")}:${String(sec).padStart(2, "0")}` : "LIVE";
    };
    const tm = setInterval(upd, 1000); upd();
    const draw = el.querySelector(".ps-x");
    const shuffle = setInterval(() => {
      const bars = el.querySelectorAll(".motd-ps .ps i");
      if (!document.getElementById("motd")) return clearInterval(shuffle);
      const r = () => 15 + Math.random() * 50;
      const v = [r(), draw ? 10 + Math.random() * 20 : 0, r()];
      [...bars].forEach((b, i) => { b.style.flex = String(v[i] || 0.0001); });
    }, 3000);
    el.addEventListener("click", () => renderAiAnalysis(`/api/ai/analysis?match_id=${encodeURIComponent(el.dataset.id)}`, renderHome));
  }
  // confetti when yesterday's forecasts came in (once per app open)
  function confettiBurst(n = 70) {
    const box = document.createElement("div"); box.className = "cf-box";
    const cols = ["#b26bff", "#ff5ce1", "#3ddc97", "#ffd23f", "#4cc9f0"];
    for (let i = 0; i < n; i++) {
      const c = document.createElement("i");
      c.style.cssText = `left:${Math.random() * 100}%;background:${cols[i % 5]};animation-delay:${Math.random() * .5}s;animation-duration:${1.6 + Math.random() * 1.4}s;--dx:${(Math.random() - .5) * 160}px;--rot:${Math.random() * 720}deg`;
      box.appendChild(c);
    }
    document.body.appendChild(box);
    setTimeout(() => box.remove(), 3600);
  }

  function probBlock(title, p, m, cls) {
    if (!p) return "";
    const row = (name, v) => `<div class="pb-row"><span class="pb-name">${esc(name)}</span>
      <span class="pb-bar"><i style="width:${v}%"></i></span><b class="pb-val">${v}%</b></div>`;
    return `<div class="an-block ${cls || ""}"><div class="an-h">${title}</div>
      ${row("П1 · " + m.team_a, p.p1)}${p.x ? row(tr("draw"), p.x) : ""}${row("П2 · " + m.team_b, p.p2)}</div>`;
  }

  // Locked bet for free users: a blurred placeholder (NOT the real pick -- the server
  // never sends it) + one clear unlock button (2026-10-20 redesign).
  function lockedPick() {
    return `<button type="button" class="vd-lock an-locked" data-go="sub">
      <span class="vd-lock-k">🎯 Ставка ИИ</span>
      <span class="vd-lock-blur" aria-hidden="true">П1 и тотал больше 2.5 @ 1.85 · уверенность высокая</span>
      <span class="vd-lock-btn">🔓 Открыть ставку — MAX от 149 ₽</span></button>`;
  }

  // Final verdict at the end of an analysis: who the AI expects to win and with what
  // probability, plus its pick -- explicitly labelled as the AI's own analysis.
  function verdictBlock(a, m) {
    const p = a.probabilities;
    if (!p) return "";
    const outcomes = [
      { name: m.team_a, v: p.p1, kind: "team" },
      { name: tr("draw"), v: p.x, kind: "draw" },
      { name: m.team_b, v: p.p2, kind: "team" },
    ].filter((o) => o.v > 0);
    outcomes.sort((x, y) => y.v - x.v);
    const top = outcomes[0];
    const head = top.kind === "draw"
      ? tr("vd_draw", { p: top.v })
      : a.double_chance
        ? `Победа или ничья: <b>${esc(top.name)}</b> — <b>${top.v + (p.x || 0)}%</b>`
        : tr("vd_win", { t: esc(top.name), p: top.v });
    const others = outcomes.slice(1).map((o) =>
      o.kind === "draw" ? tr("vd_other_draw", { p: o.v }) : tr("vd_other", { t: esc(o.name), p: o.v })).join("<br>");
    const sure = (CONF_LEVEL[a.confidence] || 0) >= 3;
    const pick = a.pick_locked ? lockedPick() : a.pick
      ? `<div class="vd-pick">🎯 ${tr(sure ? "vd_pick" : "vd_pick_risky")}: <b>${esc(a.pick.label)}</b> @ <b>${a.pick.odds.toFixed(2)}</b> · ${tr("confidence")} ${confMeter(a.confidence)}</div>`
      : "";
    return `<div class="an-block vd-block">
      <div class="an-h">${tr("vd_title")}</div>
      <div class="vd-main">${head}</div>
      ${probStrip(p, m, a.market)}
      ${others ? `<div class="vd-others">${others}</div>` : ""}
      ${pick}
      ${a.skip ? `<div class="vd-skip">⛔ <b>Совет ИИ: лучше пропустить этот матч.</b>${a.skip_reason ? " " + esc(a.skip_reason) : ""}</div>` : ""}
      <div class="vd-note">${tr("vd_note")}</div>
    </div>`;
  }

  // Secondary analysis sections fold away so the screen reads top-down: verdict, bet,
  // summary -- details on tap (2026-10-15 redesign).
  function fold(title, body, cls) {
    return `<details class="an-block an-fold ${cls || ""}"><summary class="an-h">${title}</summary><div class="fold-body">${body}</div></details>`;
  }

  // Top matches get a second, final analysis ~60 min before kick-off (bot/analysis/final_pass.py).
  function finalNotice(a, m) {
    if (a.final) return `<div class="an-block an-final">✅ <b>Финальный разбор</b> — сделан за час до матча: составы, судья и движение линии учтены.</div>`;
    const left = m.start_utc ? (new Date(m.start_utc) - Date.now()) / 60000 : 0;
    if (!m.id || left <= 0) return "";
    const opens = new Date(new Date(m.start_utc).getTime() - 60 * 60000)
      .toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Moscow" });
    return `<button type="button" class="an-final-btn" id="final-btn" data-id="${esc(m.id)}">
      <span>🔎 <b>Подробный разбор за 60 мин до матча</b></span>
      <small>${left > 60 ? `Откроется в ${opens} МСК · ` : ""}составы, судья, движение линии</small></button>`;
  }

  async function openFinal(btn) {
    haptic("light");
    btn.disabled = true;
    const small = btn.querySelector("small");
    const was = small.textContent;
    small.textContent = "⏳ ИИ готовит подробный разбор…";
    try {
      await apiUntilReady(`/api/ai/final?match_id=${encodeURIComponent(btn.dataset.id)}`, { method: "POST" }, () => true);
      renderAiAnalysis(`/api/ai/picks/view?match_id=${encodeURIComponent(btn.dataset.id)}`, analysisReturnTo);
    } catch (e) {
      toast(e.message);
      if (e.status === 402) return go("sub");
      small.textContent = was;
      btn.disabled = false;
    }
  }

  // «Ключевые цифры» card + form circles at the top of an analysis (2026-10-24).
  function formDots(f) {
    return String(f || "").toUpperCase().split("").filter((c) => "WDL".includes(c)).slice(-5)
      .map((c) => `<i class="fd fd-${c}">${c === "W" ? "В" : c === "D" ? "Н" : "П"}</i>`).join("");
  }
  function keyStatsBlock(a, m) {
    const stats = a.key_stats || [];
    const fa = formDots(a.form_a), fb = formDots(a.form_b);
    if (!stats.length && !fa && !fb) return "";
    const form = fa || fb ? `<div class="ks-form">
        <div class="ks-fr"><span>${esc(m.team_a)}</span><span class="fds">${fa || "—"}</span></div>
        <div class="ks-fr"><span>${esc(m.team_b)}</span><span class="fds">${fb || "—"}</span></div></div>` : "";
    const tiles = stats.slice(0, 6).map((k) => `<div class="ks-tile ks-${k.favours === "1" ? "a" : k.favours === "2" ? "b" : "n"}">
        <span class="ks-v">${esc(k.value)}</span><span class="ks-l">${esc(k.label)}</span>
        ${k.favours !== "none" ? `<span class="ks-who">в пользу ${esc(k.favours === "1" ? m.team_a : m.team_b)}</span>` : ""}</div>`).join("");
    return `<div class="an-block ks-block"><div class="an-h">📊 Ключевые цифры</div>${form}${tiles ? `<div class="ks-grid">${tiles}</div>` : ""}</div>`;
  }

  // A fresh analysis runs longer than the tunnel's request limit (2026-11-03): the server
  // keeps it going in the background and answers {pending: true}; ask again until the
  // result is in. Dropped connections (HTTP 524 / network) are retried too.
  async function apiUntilReady(url, options, stillWanted) {
    const wanted = stillWanted || (() => aiInAnalysis);
    const deadline = Date.now() + 8 * 60 * 1000;
    let netErrors = 0;
    for (;;) {
      let data;
      try {
        data = await api(url, options);
        netErrors = 0;
      } catch (e) {
        const transient = !e.status || e.status === 524 || e.status === 522 || e.status === 502 || e.status === 504;
        if (!transient || ++netErrors > 4 || Date.now() > deadline) throw e;
        await new Promise((r) => setTimeout(r, 3000));
        continue;
      }
      if (!data || !data.pending) return data;
      if (!wanted()) return null;
      if (Date.now() > deadline) throw new Error("Разбор занимает больше обычного — откройте матч ещё раз через минуту");
      await new Promise((r) => setTimeout(r, 2000));
    }
  }

  async function renderAiAnalysis(url, returnTo) {
    aiInAnalysis = true;
    analysisReturnTo = returnTo || renderAiMatches;
    haptic("light");
    // Step-by-step progress while a fresh analysis runs (~1 min) instead of one static
    // "loading" line (2026-10-24). Steps advance on a timer; a cached analysis returns
    // before the first tick, so it just flashes past.
    const steps = ["🔎 Ищу форму и результаты команд", "📊 Собираю статистику и таблицу", "🩹 Проверяю травмы и составы",
      "🧩 Ищу скрытые факторы: погода, усталость, тренер", "⚖️ Сравниваю с линией букмекера", "🧠 ИИ делает вывод"];
    // Animated radar + progress bar + live steps (owner 2026-11-06: "более анимировано").
    const mid = (url.match(/match_id=([^&]+)/) || [])[1];
    const lm = mid ? MATCH_INDEX[decodeURIComponent(mid)] : null;
    content.innerHTML = `<div class="ai-loading">
      ${lm ? `<div class="ld-match">${crest(lm.team_a, lm.team_a_logo, lm.team_a_flag)}<span class="ld-vs">VS</span>${crest(lm.team_b, lm.team_b_logo, lm.team_b_flag)}<div class="ld-names">${esc(lm.team_a)} — ${esc(lm.team_b)}</div></div>` : ""}
      <div class="ld-radar"><span class="ld-ring r1"></span><span class="ld-ring r2"></span><span class="ld-ring r3"></span>
        <span class="ld-sweep"></span><span class="ld-blip b1"></span><span class="ld-blip b2"></span><span class="ld-blip b3"></span>
        <span class="ld-core">🧠</span></div>
      <div class="ld-title">${tr("loading").replace(/[.…]+$/, "")}<span class="ld-dots"><i>.</i><i>.</i><i>.</i></span></div>
      <div class="ld-bar"><div class="ld-fill" id="ld-fill"></div></div>
      <div class="ld-meta"><span>Прошло: <b id="ld-time">0:00</b></span><span id="ld-pct">0%</span></div>
      <div class="ld-note">⏱ Анализ занимает в среднем <b>2–3 минуты</b> — ИИ ищет свежие данные по матчу в интернете. Не закрывайте экран, разбор придёт сам.</div>
      <div class="ld-fact" id="ld-fact"></div>
      <div class="ld-steps">${steps.map((t, i) => `<div class="ld-step" data-i="${i}" style="animation-delay:${i * 0.08}s"><span class="ld-ico"><span class="ld-wait"></span></span><span class="ld-txt">${t}</span></div>`).join("")}</div></div>`;
    window.scrollTo(0, 0);
    const t0 = Date.now();
    const clock = setInterval(() => {
      const el = document.getElementById("ld-time");
      if (!el) return clearInterval(clock);
      const s = Math.floor((Date.now() - t0) / 1000);
      el.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      // eases toward 95% (~88% at 2.5 min) -- never claims "done" before the result is in
      const pct = Math.min(95, Math.round(100 * (1 - Math.exp(-s / 70))));
      document.getElementById("ld-fill").style.width = pct + "%";
      document.getElementById("ld-pct").textContent = pct + "%";
    }, 1000);
    // live "what the AI is checking right now" ticker (owner 2026-12-14 visual pass)
    const A = lm ? lm.team_a : "хозяев", B = lm ? lm.team_b : "гостей";
    const facts = [`📈 Последние 5 матчей: ${A}`, `📉 Последние 5 матчей: ${B}`, `🤝 Личные встречи ${A} и ${B}`, `🩹 Лазарет: ${A}`, `🩹 Лазарет: ${B}`,
      "🏟 Домашняя и выездная форма", "⚖️ Как судья судит эти команды", "🌧 Погода на стадионе", "😮‍💨 Усталость: сколько дней отдыха", "💰 Куда двигается линия букмекера", "🧮 Пересчитываю вероятности", "🔁 Перепроверяю вывод"];
    let fi = 0;
    const factTimer = setInterval(() => {
      const el = document.getElementById("ld-fact");
      if (!el) return clearInterval(factTimer);
      el.classList.remove("in"); void el.offsetWidth;
      el.innerHTML = `<span class="ld-fact-k">ИИ проверяет</span>${esc(facts[fi++ % facts.length])}`; el.classList.add("in");
    }, 2600);
    let stepI = 0;
    const tick = () => {
      const el = content.querySelector(`.ld-step[data-i="${stepI}"]`);
      if (!el) return;
      const prev = content.querySelector(`.ld-step[data-i="${stepI - 1}"]`);
      if (prev && !prev.classList.contains("done")) {
        prev.classList.remove("on");
        prev.classList.add("done");
        prev.querySelector(".ld-ico").innerHTML = `<span class="ld-check">✓</span>`;
        haptic("light");
      }
      el.classList.add("on");
      el.querySelector(".ld-ico").innerHTML = `<span class="ld-spin"></span>`;
      if (stepI < steps.length - 1) stepI++;
    };
    tick();
    const stepTimer = setInterval(tick, 25000);  // steps spread over the ~2.5 min an analysis takes
    const beat = setInterval(() => hapticPattern("heartbeat"), 4000);  // radar «heartbeat» while the AI works
    let data;
    try {
      const mySeq = ++analysisSeq;
      data = await apiUntilReady(url, undefined, () => aiInAnalysis && mySeq === analysisSeq);
      clearInterval(beat);
      clearInterval(stepTimer);
      clearInterval(clock);
      if (!data || mySeq !== analysisSeq) return;  // the user left the analysis screen while it was running
    } catch (e) {
      clearInterval(stepTimer);
      clearInterval(beat);
      clearInterval(clock);
      toast(e.message);
      if (e.status === 429 && homeCache && !homeCache.has_access) return switchTab("sub");
      return analysisReturnTo();
    }
    const a = data.analysis;
    const m = data.match;
    const lockHtml = "";  // the blurred lockedPick() inside the verdict replaces this card
    const pickHtml = a.pick_locked ? lockHtml : a.pick
      ? `<div class="an-pick">
          <div class="an-pick-k">🎯 Почему эта ставка</div>
          <div class="an-why">${esc(a.reasoning)}</div>
        </div>`
      : `<div class="an-pick">
          <div class="an-pick-k">${tr("verdict")}</div>
          <div class="an-conf">${tr("confidence")} ${confMeter(a.confidence)}</div>
          <div class="an-why">${esc(a.reasoning)}</div>
          <div class="ai-sub">${tr("no_line")}</div>
        </div>`;
    content.innerHTML = `
      <div class="an-hero">
        ${m.league ? `<div class="an-league">${leagueIcon(m.league, "")} ${esc(m.league)}</div>` : ""}
        <div class="an-teams">${teamsLine(m)}</div>
        ${m.start_label ? `<div class="an-time">🕒 ${esc(m.start_label)}</div>` : ""}
      </div>
      ${verdictBlock(a, m)}
      ${keyStatsBlock(a, m)}
      ${pickHtml}
      ${finalNotice(a, m)}
      <div class="an-block"><div class="an-h">${tr("summary")}</div><div>${esc(a.summary)}</div></div>
      ${fold(tr("factors"), a.factors.map((f) => `<div class="an-f"><b>${esc(f.title)}</b><span>${esc(f.text)}</span></div>`).join(""))}
      ${a.injuries ? fold(tr("injuries"), esc(a.injuries)) : ""}
      ${a.motivation ? fold(tr("motivation"), esc(a.motivation)) : ""}
      ${fold(tr("risks"), esc(a.risks), "an-risk")}
      ${a.market ? fold(tr("p_market"), probBlock("", a.market, m, "an-probs-market fold-inner")) : ""}
      <div class="an-foot">${hitBadge(data.hit_rate ? { ...data.hit_rate } : null)}<p>${tr("an_foot")}</p></div>
      <button type="button" class="btn-ghost" id="an-back">${tr("back_list")}</button>`;
    document.getElementById("an-back").addEventListener("click", () => analysisReturnTo());
    content.querySelectorAll(".an-locked").forEach((el) => el.addEventListener("click", () => go("sub")));
    hapticPattern("reveal");  // drum-roll as the verdict appears
    const fb = document.getElementById("final-btn");
    if (fb) fb.addEventListener("click", () => openFinal(fb));
  }

  // "Who wins" accuracy: the AI's own favourite (highest %) vs the final score.
  function winnerStats(w) {
    if (!w || !w.total) return "";
    const pct = Math.round((w.wins / w.total) * 100);
    const rows = Object.entries(w.by_sport || {}).sort((a, b) => b[1].total - a[1].total).map(([k, v]) =>
      `<div class="ws-row"><span>${SPORT_EMOJI[k] || "🏆"}</span><span class="ws-bar"><i style="width:${Math.round((v.wins / v.total) * 100)}%"></i></span><b>${v.wins}/${v.total}</b></div>`).join("");
    return `<div class="ws-block"><div class="an-h">${tr("ws_title")}</div>
      <div class="ws-main"><b>${pct}%</b> · ${tr("ws_sub", { w: w.wins, n: w.total })}</div>${rows}</div>`;
  }

  function predictedLine(p) {
    if (!p.predicted || !p.probabilities) return "";
    const pr = p.probabilities;
    const who = p.predicted === "1" ? `${esc(p.team_a)} ${pr.p1}%` : p.predicted === "2" ? `${esc(p.team_b)} ${pr.p2}%` : `${tr("draw")} ${pr.x}%`;
    const mark = p.winner_result === "win" ? " ✅" : p.winner_result === "lose" ? " ❌" : "";
    return `<div class="pk-pred">🏁 ${tr("ws_pred")}: <b>${who}</b>${mark}</div>`;
  }

  function pickCard(p) {
    const r = p.stat_result;  // win pick -> predicted winner; totals pick -> the total itself
    let res = r === "win" ? `<span class="res win">${tr("won")}</span>` : r === "lose" ? `<span class="res lose">${tr("lost")}</span>` : "";
    if (!res && p.start_utc && new Date(p.start_utc) < Date.now()) {
      // started but not judged yet (or no results feed for it): say so instead of vanishing
      res = `<span class="res wait">${p.score ? "без зачёта" : "⏳ ждём результат"}</span>`;
    }
    const body = p.locked
      ? `<div class="pk-locked">${tr("pick_locked")}</div>`
      : `${predictedLine(p)}<div class="pk-pick">🎯 ${esc(p.label)} <span class="an-odds">@ ${Number(p.odds).toFixed(2)}</span></div>
         <div class="an-conf">${confMeter(p.confidence)}</div>
         ${p.reasoning ? `<div class="pk-why">${esc(p.reasoning)}</div>` : ""}`;
    // Openable (full разбор on tap) whenever we actually have a match_id and the
    // pick isn't paywall-hidden -- owner 2026-10-09: "нажимаешь на события а они
    // полностью не открываются" (the card only ever showed the one-line reasoning).
    const openable = !p.locked && p.match_id;
    return `<div class="pk-card${openable ? " pk-clickable" : ""}"${openable ? ` data-id="${esc(p.match_id)}"` : ""}>
      <div class="pk-top"><span class="pk-league">${esc(p.league)}</span>${res}</div>
      <div class="pk-teams">${SPORT_EMOJI[p.sport] || ""} ${teamsLine(p)}${p.score ? ` <b>${esc(p.score)}</b>` : ""}</div>
      ${body}</div>`;
  }

  async function renderPicks() {
    aiInAnalysis = false;
    const data = await api("/api/ai/picks");
    const h = homeCache ? homeCache.hit_rate : null;
    let html = `<div class="pk-stat">${hitBadge(h)}<div class="ai-sub">${tr("pk_note")}</div></div>`;
    if (!data.pro) html += `<button type="button" class="pro-buy wide" data-go="sub">${tr("open_picks")}</button>`;
    html += `<h3 class="sec-h">${tr("upcoming")}</h3>`;
    html += data.upcoming.length ? data.upcoming.map(pickCard).join("") : `<div class="ai-empty">${tr("pk_wait")}</div>`;
    if (data.recent.length) html += `<h3 class="sec-h">${tr("recent")}</h3>` + data.recent.map(pickCard).join("");
    content.innerHTML = html;
    content.querySelectorAll("[data-go]").forEach((el) => el.addEventListener("click", () => go(el.dataset.go)));
    content.querySelectorAll(".pk-clickable").forEach((el) => el.addEventListener("click", () => {
      haptic("light");
      renderAiAnalysis(`/api/ai/picks/view?match_id=${encodeURIComponent(el.dataset.id)}`, renderPicks);
    }));
  }

  function exCard(e, title, mine) {
    const res = (p) => p.result === "win" ? " ✅" : p.result === "lose" ? " ❌" : "";
    return `<div class="ex-card${mine ? " ex-mine" : ""}"><div class="ex-head"><span>${title}</span>${e.total_odds ? `<span class="ex-total">${tr("ex_odds", { k: e.total_odds.toFixed(2) })}</span>` : '<span class="hb-lock">🔒 MAX</span>'}</div>${e.locked ? `<button type="button" class="pro-buy wide ex-unlock" data-go="sub">🔒 Открыть исходы в MAX</button>` : ""}
        ${e.legs.map((p) => `<div class="ex-leg"><div class="pk-teams">${SPORT_EMOJI[p.sport] || ""} ${teamsLine(p)}${p.score ? ` <b>${esc(p.score)}</b>` : ""}</div>
          <div class="ex-pick">${p.locked ? tr("hidden") : `${esc(p.label)} <span class="an-odds">@ ${Number(p.odds).toFixed(2)}</span>${res(p)}`}</div></div>`).join("")}</div>`;
  }

  function exQuotaText(q) {
    if (!q || q.limit == null) return tr("exf_unlim");
    if (q.bonus) return tr("exf_bonus", { n: q.left });
    if (q.period === "max") return tr("exf_max_only");
    if (q.left) return tr("exf_left", { n: q.left, l: q.limit });
    const when = q.next_at ? new Date(q.next_at).toLocaleString(currentLang === "en" ? "en-GB" : "ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
    return tr("exf_next", { t: when });
  }

  // «Пригласить друга»: +days and +1 «Найти экспресс» per friend (paid out by the bot).
  function inviteBlock() {
    const h = homeCache;
    if (!h || !h.bot_username) return "";
    const uid = tg && tg.initDataUnsafe && tg.initDataUnsafe.user ? tg.initDataUnsafe.user.id : "";
    if (!uid) return "";
    const link = `https://t.me/${h.bot_username}?start=${uid}`;
    return `<div class="invite-box"><div class="an-h">${tr("inv_h")}</div>
      <div class="ai-sub">${tr("inv_t", { d: h.referral ? h.referral.days : 3, e: h.referral ? h.referral.expresses : 1 })}</div>
      <button type="button" class="pro-buy wide" id="inv-btn" data-link="${esc(link)}">${tr("inv_btn")}</button></div>`;
  }
  function wireInvite() {
    const b = document.getElementById("inv-btn");
    if (!b) return;
    b.addEventListener("click", () => {
      haptic("light");
      const url = `https://t.me/share/url?url=${encodeURIComponent(b.dataset.link)}&text=${encodeURIComponent(tr("inv_share"))}`;
      if (tg && tg.openTelegramLink) tg.openTelegramLink(url); else window.open(url, "_blank");
    });
  }

  async function renderExpress() {
    const data = await api("/api/ai/express");
    const q = data.quota;
    if (q && q.left === 0 && data.bonus > 0) q.left = data.bonus, q.bonus = true;
    let html = `<div class="ai-intro">${tr("ex_intro")}</div>
      <div class="exf-box">
        <button type="button" class="pro-buy wide exf-btn" id="exf-btn"${q && q.left === 0 && q.period !== "max" ? " disabled" : ""}>${tr("exf_btn")}</button>
        <div class="ai-sub">${exQuotaText(q)}</div>
      </div>`;
    if (data.mine && data.mine.length) {
      html += `<h3 class="sec-h">${tr("exf_mine")}</h3>` + data.mine.map((e) => exCard(e, "🔥 " + tr("exf_one"), true)).join("");
    }
    if (q && q.left === 0 && q.period === "max") html += `<button type="button" class="btn-ghost wide" data-go="sub">${tr("exf_more")}</button>`;
    html += inviteBlock();
    html += `<h3 class="sec-h">${tr("exf_all")}</h3>`;
    if (!data.pro) html += `<button type="button" class="pro-buy wide" data-go="sub">${tr("open_ex")}</button>`;
    if (!data.expresses.length) html += `<div class="ai-empty">${tr("ex_wait")}</div>`;
    data.expresses.forEach((e, i) => { html += exCard(e, tr("ex_n", { n: i + 1 }), false); });
    content.innerHTML = html;
    wireInvite();
    content.querySelectorAll(".ex-unlock").forEach((el) => el.addEventListener("click", () => go("sub")));
    const btn = document.getElementById("exf-btn");
    btn.addEventListener("click", async () => {
      haptic("medium");
      if (q && q.left === 0 && q.period === "max") { toast(tr("exf_buy")); go("sub"); return; }  // no MAX: sell it
      btn.disabled = true;
      btn.textContent = tr("exf_busy");
      try {
        await api("/api/ai/express/find", { method: "POST" });
        hapticNotify("success");
        await renderExpress();
      } catch (e) {
        toast(e.message);
        btn.disabled = false;
        btn.textContent = tr("exf_btn");
      }
    });
    content.querySelectorAll("[data-go]").forEach((el) => el.addEventListener("click", () => go(el.dataset.go)));
  }

  // Top-5 questions (owner 2026-12-09: «в помощи сделай топ 5 вопросов и пояснения»).
  const FAQ = [
    ["🧠", "Как получить разбор матча?",
      "Откройте <b>«ИИ-Прогнозы»</b> и выберите матч из списка — или нажмите <b>«Узнать шансы на матч»</b> и впишите две команды (можно загрузить скриншот из букмекера). ИИ соберёт форму команд, личные встречи, новости и коэффициенты и примерно за минуту выдаст итог: кто победит, какую ставку взять и насколько он уверен."],
    ["🎟", "Сколько разборов можно сделать?",
      "Разборы доступны с MAX. В <b>пробном MAX — 5 разборов в день</b>, в <b>купленном MAX — 10 в день</b>. Лимит обновляется в 00:00 по Москве. Повторно открыть матч, разобранный сегодня, — бесплатно. Если ИИ советует «лучше пропустить», разбор из лимита не списывается."],
    ["💎", "Как купить MAX?",
      "Нажмите <b>«MAX»</b> в нижнем меню, выберите тариф и способ оплаты: Telegram Stars, карта или СБП. <b>Первая неделя — 149 ₽.</b> Доступ включается сразу после оплаты, а за 24 часа до окончания бот напомнит о продлении."],
    ["🎁", "Как получить бонусные разборы и дни?",
      "Выиграли по прогнозу? На главной нажмите <b>«📸 Поделиться выигрышем»</b> и загрузите скриншот купона — после проверки начислим <b>+3 разбора</b>. Пригласите друга по своей ссылке — получите <b>+3 дня MAX</b>, как только он запустит бота."],
    ["📊", "Как читать прогноз?",
      "<b>Итог ИИ</b> — вероятность победы каждой стороны. <b>Ставка ИИ</b> — исход и коэффициент, которые ИИ считает самыми выгодными. <b>Уверенность</b> — от «очень низкой» до «очень высокой»: чем выше, тем сильнее данные подтверждают ставку. Блок <b>«Почему эта ставка»</b> объясняет логику. Это аналитика, а не гарантия выигрыша — ставьте разумные суммы. 18+"],
  ];

  function renderHelp() {
    const block = (h, t) => `<div class="an-block"><div class="an-h">${tr(h)}</div><div>${tr(t)}</div></div>`;
    const faq = FAQ.map(([ic, q, a], i) => `<details class="faq-item"${i === 0 ? " open" : ""}>
        <summary><span class="faq-n">${i + 1}</span><span class="faq-q">${ic} ${q}</span></summary>
        <div class="faq-a">${a}</div></details>`).join("");
    content.innerHTML = `
      <h3 class="sec-h">❓ Частые вопросы</h3>
      <div class="faq">${faq}</div>
      <p class="faq-more">Не нашли ответ? Напишите менеджеру — кнопка внизу.</p>
      ${block("h_ai", "h_ai_t")}${block("h_st", "h_st_t")}${block("h_ex", "h_ex_t")}${block("h_lim", "h_lim_t")}
      <div class="an-block"><div class="an-h">${tr("h_lang")}</div><div class="lang-row">
        <button class="pro-chip lang-set" data-lang="ru">🇷🇺 Русский</button><button class="pro-chip lang-set" data-lang="en">🇬🇧 English</button><button class="pro-chip lang-set" data-lang="tg">🇹🇯 Тоҷикӣ</button></div></div>
      <button type="button" class="pro-buy wide" data-go="support">${tr("h_support")}</button>
      <p class="home-note">${tr("h_note")}</p>`;
    content.querySelectorAll("[data-go]").forEach((el) => el.addEventListener("click", () => go(el.dataset.go)));
    content.querySelectorAll(".lang-set").forEach((b) =>
      b.addEventListener("click", () => {
        const item = document.querySelector(`.lang-menu-item[data-lang="${b.dataset.lang}"]`);
        if (item) item.click();
      }));
  }

  function wireAdminBankBtn() {
    const b = document.getElementById("admin-bank-btn");
    if (b) b.addEventListener("click", () => { haptic("light"); renderAiBankroll(); });
    const a = document.getElementById("admin-activity-btn");
    if (a) a.addEventListener("click", () => { haptic("light"); renderAdminActivity(); });
    const sb = document.getElementById("admin-subs-btn");
    if (sb) sb.addEventListener("click", () => { haptic("light"); renderAdminSubs("paid"); });
    const fb = document.getElementById("admin-funnel-btn");
    if (fb) fb.addEventListener("click", () => { haptic("light"); renderAdminFunnel(7); });
    const up = document.getElementById("admin-userpicks-btn");
    if (up) up.addEventListener("click", () => { haptic("light"); renderAdminUserPicks(); });
    const x = document.getElementById("admin-expresses-btn");
    if (x) x.addEventListener("click", () => { haptic("light"); renderAdminExpresses(); });
  }

  // Past expresses: the daily auto-built ones pushed to everyone, and the ones
  // individual users found with «Найти экспресс» (owner 2026-10-10).
  function exBadge(st) {
    return { win: "✅ Прошёл", lose: "❌ Не прошёл", void: "↩ Возврат", pending: "⏳ Ждём" }[st] || "";
  }

  async function renderAdminExpresses() {
    const s = await api("/api/admin/expresses");
    const legRow = (p) => `<div class="ex-leg"><div class="pk-teams">${SPORT_EMOJI[p.sport] || ""} ${teamsLine(p)}${p.score ? ` <b>${esc(p.score)}</b>` : ""}</div>
      <div class="ex-pick">${esc(p.label)} <span class="an-odds">@ ${Number(p.odds).toFixed(2)}</span>${p.result === "win" ? " ✅" : p.result === "lose" ? " ❌" : ""}</div></div>`;
    const dailyCards = s.daily.length
      ? s.daily.map((e) => {
          const time = new Date(e.sent_at).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
          return `<div class="ex-card ex-st-${e.status}"><div class="ex-head"><span>${time}</span><span class="ex-total">${exBadge(e.status)} @ ${e.total_odds.toFixed(2)}</span></div>
            ${e.legs.map(legRow).join("")}</div>`;
        }).join("")
      : `<div class="news-empty">Пока ничего не рассылалось</div>`;
    const foundCards = s.found.length
      ? s.found.map((e) => {
          const time = new Date(e.found_at).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
          return `<div class="ex-card ex-st-${e.status}"><div class="ex-head"><span>${e.chat_id} · ${time}</span><span class="ex-total">${exBadge(e.status)}${e.total_odds ? ` @ ${Number(e.total_odds).toFixed(2)}` : ""}</span></div>
            ${e.legs.map(legRow).join("")}</div>`;
        }).join("")
      : `<div class="news-empty">Никто ещё не искал экспресс</div>`;
    content.innerHTML = `
      ${s.summary && s.summary.total ? `<div class="ex-sum">Прошло <b>${s.summary.win} из ${s.summary.total}</b> рассчитанных экспрессов (${Math.round(s.summary.win / s.summary.total * 100)}%)</div>` : ""}
      <h3 class="sec-h">📈 Экспрессы дня (рассылка всем)</h3>
      ${dailyCards}
      <h3 class="sec-h">🔍 Найдены пользователями</h3>
      ${foundCards}
      <button type="button" class="btn-ghost wide" id="expresses-back">← К админке</button>`;
    document.getElementById("expresses-back").addEventListener("click", renderAdmin);
  }

  // Admin: what each (anonymous) user analysed and whether it came in (owner 2026-10-23).
  async function renderAdminUserPicks() {
    const d = await api("/api/admin/user_picks");
    const mark = (h) => (h === "win" ? "✅" : h === "lose" ? "❌" : "⏳");
    const cards = d.users.length ? d.users.map((u) => {
      const done = u.win + u.lose;
      const head = `<b>${esc(u.alias)}</b>${u.alias.startsWith("ID ") ? "" : ` <span class="admin-id">${u.chat_id}</span>`} · разборов: ${u.picks.length}${done ? ` · зашло <b>${u.win} из ${done}</b> (${Math.round(u.win / done * 100)}%)` : ""}`;
      const rows = u.picks.map((p) => `<div class="up-row"><span class="up-mark">${mark(p.hit)}</span>
        <span class="up-main">${SPORT_EMOJI[p.sport] || "🏆"} ${esc(p.team_a)} — ${esc(p.team_b)}${p.score ? ` <b>${esc(p.score)}</b>` : ""}
        <small>${esc(p.label || "")}${p.odds ? ` @ ${Number(p.odds).toFixed(2)}` : ""} · ${esc(p.start_label || "")} · открыл ${esc(p.day)}</small></span></div>`).join("");
      return `<details class="up-card"><summary>${head}</summary>${rows}</details>`;
    }).join("") : `<div class="news-empty">Пользователи пока ничего не разбирали</div>`;
    content.innerHTML = `<h3 class="sec-h">📋 Разборы пользователей</h3>
      <p class="ai-sub">Анонимно: у каждого постоянный код, без имени и ID. Админы не учитываются. ✅ зашло · ❌ не зашло · ⏳ ещё не сыграно</p>
      ${cards}
      <button type="button" class="btn-ghost wide" id="up-back">← К админке</button>`;
    document.getElementById("up-back").addEventListener("click", renderAdmin);
  }

  // Admin «Воронка» (owner 2026-12-10): distinct users per step, where people drop off.
  const FUNNEL_LABELS = { new: "🆕 Новые пользователи", open_app: "📱 Открыли приложение", ai_matches: "📋 Листали матчи ИИ",
    ai_analysis: "🧠 Открыли разбор", paywall: "💎 Открыли оплату", pay_click: "👆 Нажали «оплатить»", paid: "✅ Оплатили" };
  async function renderAdminFunnel(days) {
    const s = await api(`/api/admin/funnel?days=${days}`);
    const base = Math.max(1, ...s.steps.filter((x) => x.key !== "new").map((x) => x.n));
    let prev = null;
    const rows = s.steps.map((x) => {
      const pct = Math.round((x.n / base) * 100);
      const drop = x.key !== "new" && prev && prev > 0 ? ` <span class="fn-drop">${Math.round((x.n / prev) * 100)}% от пред.</span>` : "";
      if (x.key !== "new") prev = x.n;
      return `<div class="fn-row"><div class="fn-top"><span>${FUNNEL_LABELS[x.key] || x.key}</span><b>${x.n}</b></div>
        ${x.key === "new" ? "" : `<div class="fn-bar"><i style="width:${pct}%"></i></div>`}${drop}</div>`;
    }).join("");
    const mp = s.morning_push;
    content.innerHTML = `
      <div class="seg-row">${[1, 7, 30].map((d) => `<button type="button" class="seg-btn${d === days ? " active" : ""}" data-fd="${d}">${d === 1 ? "Сегодня" : d + " дн."}</button>`).join("")}</div>
      <h3 class="sec-h">Воронка за ${days === 1 ? "сутки" : days + " дн."}</h3>
      ${rows}
      <h3 class="sec-h">☀️ «Матч дня» по утрам</h3>
      <div class="admin-row"><span>Подписались</span><span>${mp.yes}</span></div>
      <div class="admin-row"><span>Отказались</span><span>${mp.no}</span></div>
      <div class="admin-row"><span>Не ответили</span><span>${mp.unasked}</span></div>
      <button type="button" class="btn-ghost wide" id="funnel-back">← К админке</button>`;
    content.querySelectorAll("[data-fd]").forEach((b) => b.addEventListener("click", () => renderAdminFunnel(+b.dataset.fd)));
    document.getElementById("funnel-back").addEventListener("click", renderAdmin);
  }

  // Admin «Подписки» (owner 2026-12-08): who is subscribed and who isn't.
  // paid = bought MAX and it's active, free = trial / gifted days, none = no access.
  async function renderAdminSubs(filter) {
    const s = await api("/api/admin/subscribers");
    const LBL = { paid: "💎 Купили", free: "🎁 Пробный", none: "⛔ Без доступа" };
    const dt = (iso) => (iso ? new Date(iso).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit" }) : "—");
    const rows = s.users.filter((u) => u.status === filter);
    const list = rows.length
      ? rows.map((u) => {
          const until = u.status === "none" ? `истекло ${dt(u.access_end)}` : `до ${dt(u.access_end)}`;
          const pay = u.ever_paid ? `💰 ${u.pay_count}× · ${u.paid_rub} ₽ · последняя ${dt(u.last_paid_at)}` : "не покупал";
          return `<div class="admin-user-row"><div class="admin-user-top"><span>${whoName(u)}</span><span>${until}</span></div>
            <div class="admin-user-period">${pay} · с нами с ${dt(u.joined)}</div></div>`;
        }).join("")
      : `<div class="news-empty">Здесь пока никого</div>`;
    const tabs = ["paid", "free", "none"].map((k) =>
      `<button type="button" class="chip subs-tab${k === filter ? " active" : ""}" data-f="${k}">${LBL[k]} · ${s.counts[k]}</button>`).join("");
    content.innerHTML = `
      <div class="st-hero">
        <div class="st-big">${s.counts.paid}</div>
        <div class="st-cap">Сейчас с купленным MAX</div>
        <div class="ai-sub">Покупали хоть раз: ${s.ever_paid} · Выручка: ${s.revenue_rub} ₽</div>
      </div>
      <div class="subs-tabs" style="display:flex;flex-wrap:wrap;gap:6px;margin:10px 0">${tabs}</div>
      ${list}
      <button type="button" class="btn-ghost wide" id="subs-back" style="margin-top:10px">← К админке</button>`;
    content.querySelectorAll(".subs-tab").forEach((b) =>
      b.addEventListener("click", () => { haptic("light"); renderAdminSubs(b.dataset.f); }));
    document.getElementById("subs-back").addEventListener("click", renderAdmin);
  }

  // Who actually used the app today and what they did most, admins excluded entirely
  // both as viewers and from the numbers themselves (owner 2026-10-09).
  async function renderAdminActivity() {
    const s = await api("/api/admin/activity");
    const maxCount = Math.max(1, ...s.actions.map((a) => a.count));
    const actionRows = s.actions.length
      ? s.actions.map((a) => `<div class="ws-row"><span>${esc(a.label)}</span><span class="ws-bar"><i style="width:${Math.round((a.count / maxCount) * 100)}%"></i></span><b>${a.count}</b></div>`).join("")
      : `<div class="news-empty">Сегодня действий ещё не было</div>`;
    const userRows = s.users.length
      ? s.users.map((u) => {
          const time = u.last_at ? new Date(u.last_at).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }) : "";
          const acts = u.actions.map((a) => ACTION_LABELS_RU[a] || a).join(", ");
          return `<div class="admin-user-row"><div class="admin-user-top"><span>${whoName(u)}</span><span>${time}</span></div>
            <div class="admin-user-period">${u.count}× · ${esc(acts)}</div></div>`;
        }).join("")
      : `<div class="news-empty">Никто ещё не заходил сегодня</div>`;
    content.innerHTML = `
      <div class="st-hero">
        <div class="st-big">${s.active_users}</div>
        <div class="st-cap">Активных пользователей сегодня (без админов)</div>
        <div class="ai-sub">Всего действий: ${s.total_actions}</div>
      </div>
      <h3 class="sec-h">Что делали чаще всего</h3>
      ${actionRows}
      <h3 class="sec-h">Последние активные (до 30)</h3>
      ${userRows}
      <button type="button" class="btn-ghost wide" id="activity-back">← К админке</button>`;
    document.getElementById("activity-back").addEventListener("click", renderAdmin);
  }
  const ACTION_LABELS_RU = { open_app: "Открыл приложение", ai_matches: "Листал матчи ИИ", ai_analysis: "Разбор матча",
    ai_screenshot: "Разбор по скриншоту", picks: "Мои прогнозы", express: "Экспрессы",
    express_find: "Искал экспресс", settings: "Настройки" };

  // Vilka search runs VILKI_RUN_DAYS after «Запустить», then switches itself off.
  async function vilkiRunBanner() {
    let h;
    try { h = await api("/api/home"); homeCache = h; } catch (e) { return; }
    const bar = document.createElement("div");
    bar.className = "vk-run";
    if (h.vilki_active) {
      const until = h.vilki_until ? new Date(h.vilki_until).toLocaleString(currentLang === "en" ? "en-GB" : "ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
      bar.innerHTML = `<span>🟢 ${tr("vk_on")}${until ? " " + tr("vk_until", { d: until }) : ""}</span><button type="button" class="btn-ghost vk-stop">⏸ ${tr("vk_stop")}</button>`;
      bar.querySelector("button").addEventListener("click", async () => {
        try {
          await api("/api/vilki/stop", { method: "POST" });
          haptic("medium");
          toast(tr("vk_stopped"));
          switchTab("vilki");
        } catch (e) {
          toast(e.message);
        }
      });
    } else {
      bar.innerHTML = `<span>🔕 ${tr("vk_off")}</span><button type="button" class="pro-buy">🚀 ${tr("vk_start", { n: h.vilki_run_days })}</button>`;
      bar.querySelector("button").addEventListener("click", async () => {
        try {
          await api("/api/vilki/start", { method: "POST" });
          haptic("medium");
          toast(tr("vk_started", { n: h.vilki_run_days }));
          switchTab("vilki");
        } catch (e) {
          toast(e.message);
          if (e.status === 402) switchTab("sub");
        }
      });
    }
    content.prepend(bar);
  }

  function renderUserChip() {
    const el = document.getElementById("user-chip");
    if (!el) return;
    const u = (tg && tg.initDataUnsafe && tg.initDataUnsafe.user) || {};
    const name = esc(u.username || u.first_name || "");
    const ava = u.photo_url ? `<img src="${esc(u.photo_url)}" alt="">` : `<span>${esc((u.first_name || "?")[0])}</span>`;
    // purple plasma-lightning ring around the avatar (owner 2026-11-12): two dashed rings
    // run through a jittering turbulence filter so they crackle like electricity
    const plasma = `<svg class="uc-plasma" viewBox="0 0 48 48" aria-hidden="true"><defs><filter id="ucZap" x="-30%" y="-30%" width="160%" height="160%">
      <feTurbulence type="fractalNoise" baseFrequency="0.09" numOctaves="2" seed="1" result="n"><animate attributeName="seed" values="1;7;3;9;5;2;8;4" dur="0.6s" repeatCount="indefinite"/></feTurbulence>
      <feDisplacementMap in="SourceGraphic" in2="n" scale="5" xChannelSelector="R" yChannelSelector="G"/></filter></defs>
      <circle class="uc-z2" cx="24" cy="24" r="19" filter="url(#ucZap)"/><circle class="uc-z1" cx="24" cy="24" r="19" filter="url(#ucZap)"/></svg>`;
    el.innerHTML = `<span class="uc-orb">${plasma}<span class="uc-ava">${ava}</span></span><span class="uc-text"><b>${name}</b><small>ID: ${u.id || ""}</small></span>`;
  }

  document.querySelectorAll(".bn-item").forEach((b) => b.addEventListener("click", () => go(b.dataset.go)));
  // Logo -> home (the bottom bar's middle button now opens the MAX payment screen).
  const brand = document.querySelector(".brand");
  if (brand) brand.addEventListener("click", () => go("home"));
  const screenBack = document.getElementById("screen-back");
  if (screenBack) screenBack.addEventListener("click", () => {
    if (aiInAnalysis && analysisReturnTo) {
      haptic("light");
      analysisReturnTo().catch((e) => toast(e.message));
      window.scrollTo(0, 0);
      return;
    }
    go(PARENT[currentTab] || "home");
  });
  document.querySelectorAll("[data-icon]").forEach((el) => { el.innerHTML = icon(el.dataset.icon, 22); });
  renderUserChip();
  applyNavLabels();

  // Falling money removed (owner 2026-11-12); lightning stays ("молнии оставь"), snow lives in winter.js.
  // Purple lightning strikes in the background every few seconds (owner's request,
  // 2026-10-03). Draws only while a bolt is fading out; idle otherwise.
  (function lightning() {
    if (REDUCE_MOTION) return;
    const canvas = document.createElement("canvas");
    canvas.id = "lightning";
    document.body.prepend(canvas);
    const flash = document.createElement("div");
    flash.id = "lightning-flash";
    document.body.prepend(flash);
    const ctx = canvas.getContext("2d");
    let w = 0, h = 0, dpr = 1;
    function resize() {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = window.innerWidth;
      h = window.innerHeight;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    resize();
    window.addEventListener("resize", resize);

    function boltPath(x, y, len, angle, depth) {
      const pts = [[x, y]];
      const steps = 10 + ((Math.random() * 8) | 0);
      const branches = [];
      for (let i = 0; i < steps; i++) {
        angle += (Math.random() - 0.5) * 0.9;
        x += Math.sin(angle) * (len / steps);
        y += Math.cos(angle) * (len / steps);
        pts.push([x, y]);
        if (depth < 2 && Math.random() < 0.22) branches.push(boltPath(x, y, len * 0.45, angle + (Math.random() - 0.5) * 1.6, depth + 1));
      }
      return { pts, branches, width: depth === 0 ? 3 : 1.6 };
    }
    function drawBolt(b, alpha) {
      ctx.beginPath();
      b.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.strokeStyle = `rgba(214, 170, 255, ${alpha})`;
      ctx.lineWidth = b.width;
      ctx.shadowColor = "rgba(178, 107, 255, 0.95)";
      ctx.shadowBlur = 22;
      ctx.stroke();
      ctx.strokeStyle = `rgba(255, 255, 255, ${alpha * 0.9})`;
      ctx.lineWidth = b.width * 0.4;
      ctx.stroke();
      b.branches.forEach((br) => drawBolt(br, alpha * 0.8));
    }
    function strike() {
      if (document.hidden) return schedule();
      const bolt = boltPath(w * (0.1 + Math.random() * 0.8), -10, h * (0.45 + Math.random() * 0.35), (Math.random() - 0.5) * 0.4, 0);
      flash.classList.remove("on");
      void flash.offsetWidth;
      flash.classList.add("on");
      const start = performance.now();
      (function fade(now) {
        const t = (now - start) / 650;
        ctx.clearRect(0, 0, w, h);
        if (t < 1) {
          // a couple of quick flickers, then fade
          const flicker = t < 0.25 ? (Math.random() < 0.5 ? 1 : 0.35) : 1 - t;
          drawBolt(bolt, Math.max(0, flicker));
          requestAnimationFrame(fade);
        } else {
          schedule();
        }
      })(start);
    }
    function schedule() {
      setTimeout(strike, 2500 + Math.random() * 4500);
    }
    schedule();
  })();


  boot();
})();
