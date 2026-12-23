/**
 * Логика кабинета Nux.
 *
 * Файл лежит вне `static/` и отдаётся только авторизованному пользователю
 * вместе с разметкой (`GET /app`, см. routers/cabinet.py): в исходниках
 * лендинга не должно быть ни названий услуг, ни работы с оплатой.
 *
 * Обёрнуто в IIFE, чтобы повторная загрузка кабинета не сталкивала объявления
 * с `landing.js` (оба файла выполняются в одной глобальной области).
 */
(function () {
    'use strict';

    const jwtToken = localStorage.getItem('jwt') || '';

    // ========== Утилиты ==========

    /** Экранирование HTML для защиты от XSS. */
    function escapeHtml(str) {
        const div = document.createElement('div');
        div.appendChild(document.createTextNode(str));
        return div.innerHTML;
    }

    /** Достаёт текст ошибки из тела ответа FastAPI (поле `detail`). */
    function extractErrorMessage(errorText) {
        try {
            const { detail } = JSON.parse(errorText);
            if (typeof detail === 'string') return detail;
            if (Array.isArray(detail)) {
                const messages = detail.map(item => item && item.msg).filter(Boolean);
                if (messages.length) return messages.join('; ');
            }
        } catch {
            // Ответ не JSON — показываем как есть
        }
        return errorText;
    }

    /** Выход: чистим сессию и возвращаемся на лендинг. */
    function logout() {
        localStorage.removeItem('jwt');
        localStorage.removeItem('username');
        window.location.href = '/';
    }

    /** Универсальный клиент API кабинета. */
    async function apiCall(path, options = {}) {
        const headers = { 'Content-Type': 'application/json' };
        if (jwtToken) headers['Authorization'] = `Bearer ${jwtToken}`;

        const response = await fetch(path, { ...options, headers });

        // Протухший токен — выходим и просим войти заново
        if (response.status === 401) {
            alert('Сессия истекла. Войдите заново.');
            logout();
            throw new Error('Сессия истекла. Войдите заново.');
        }

        if (!response.ok) {
            throw new Error(extractErrorMessage(await response.text()));
        }

        if (response.status === 204) return null;

        return response.json();
    }

    /** Показать индикатор загрузки на элементе. */
    function setLoading(elementId, loading) {
        const el = document.getElementById(elementId);
        if (!el) return;
        if (loading) {
            el.dataset.loading = 'true';
        } else {
            delete el.dataset.loading;
        }
    }

    function closeModal(modalId) {
        const modal = document.getElementById(modalId);
        if (modal) modal.classList.remove('active');
    }

    // ========== Стили кабинета ==========

    /*
        Платежи не должны быть видны гостю, поэтому стили оплаты лежат в бандле
        кабинета (он отдаётся только авторизованным), а не в публичном
        `/static/style.css`. Вставляем их отдельным элементом стилей в `<head>`:
        разметку страница получает через `innerHTML`, и тег стилей внутри неё
        обрывается на закрывающем теге, встреченном в CSS-комментарии.
    */
    const CABINET_STYLES = `
        /* Форма оплаты повторяет вид карточек ниже: та же поверхность и тень */
        .pay-form {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 16px;
            box-shadow: var(--shadow-card);
            padding: 1.25rem 1.5rem;
            margin: 1rem 0;
        }

        .pay-fields {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
            gap: 1rem 1.25rem;
        }

        .pay-field {
            display: flex;
            flex-direction: column;
            gap: 0.4rem;
        }

        .pay-field label {
            margin: 0;
            font-size: 0.85rem;
            font-weight: 600;
            color: var(--text-secondary);
        }

        /* Нативная стрелка заезжала под длинный текст — рисуем свою */
        .pay-field select {
            margin: 0;
            padding: 0.7rem 2.6rem 0.7rem 0.9rem;
            border-radius: 12px;
            border: 2px solid var(--border);
            background-color: var(--input-bg);
            background-image: url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20width='20'%20height='20'%20viewBox='0%200%2024%2024'%20fill='none'%20stroke='%2364748b'%20stroke-width='2.5'%20stroke-linecap='round'%20stroke-linejoin='round'%3E%3Cpath%20d='M6%209l6%206%206-6'/%3E%3C/svg%3E");
            background-repeat: no-repeat;
            background-position: right 0.9rem center;
            background-size: 1.1rem;
            -webkit-appearance: none;
            appearance: none;
            font-size: 0.95rem;
            font-weight: 500;
            color: var(--text-strong);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            cursor: pointer;
            transition: border-color 0.2s ease, box-shadow 0.2s ease;
        }

        .pay-field select:hover {
            border-color: var(--border-strong);
        }

        .pay-field select:focus {
            border-color: var(--accent);
            box-shadow: 0 0 0 3px var(--accent-ring);
        }

        /* Стрелка в data-URI не знает про currentColor — в тёмной теме светлее */
        :root[data-theme="dark"] .pay-field select {
            background-image: url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20width='20'%20height='20'%20viewBox='0%200%2024%2024'%20fill='none'%20stroke='%23cbd5e1'%20stroke-width='2.5'%20stroke-linecap='round'%20stroke-linejoin='round'%3E%3Cpath%20d='M6%209l6%206%206-6'/%3E%3C/svg%3E");
        }

        .pay-form > button {
            width: 100%;
            margin-top: 1.25rem;
        }

        .pay-card {
            background: var(--surface);
            border: 1px solid var(--border);
            border-left: 4px solid var(--accent);
            border-radius: 16px;
            box-shadow: var(--shadow-card);
            padding: 1.25rem;
            margin: 1rem 0;
        }

        .pay-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.75rem;
            margin-bottom: 0.75rem;
        }

        .pay-tag {
            background: var(--accent-soft);
            color: var(--accent);
            border-radius: 999px;
            padding: 0.25rem 0.75rem;
            font-size: 0.8125rem;
            font-weight: 600;
            white-space: nowrap;
        }

        .pay-summary {
            margin: 0 0 1rem;
        }

        .pay-summary > div {
            display: flex;
            justify-content: space-between;
            gap: 1rem;
            padding: 0.4rem 0;
            border-bottom: 1px dashed var(--border);
        }

        .pay-summary > div:last-child {
            border-bottom: none;
        }

        .pay-summary dt {
            color: var(--text-muted);
            font-size: 0.9rem;
        }

        .pay-summary dd {
            margin: 0;
            font-weight: 600;
            color: var(--text-strong);
            text-align: right;
        }

        .pay-card > .btn-primary {
            width: 100%;
        }

        #donationHistory .service {
            margin: 0.75rem 0;
        }

        #donationHistory .pay-tag {
            margin-left: 0.5rem;
        }

        /* Объявления админа в кабинете */
        .notifications-list {
            display: flex;
            flex-direction: column;
            gap: 0.75rem;
            margin-bottom: 1.5rem;
        }

        .notifications-list:empty {
            display: none;
        }

        .notice-card {
            background: var(--surface);
            border: 1px solid var(--border);
            border-left: 4px solid var(--accent);
            border-radius: 12px;
            padding: 1rem 1.25rem;
            box-shadow: var(--shadow-card);
        }

        .notice-head {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 1rem;
            margin-bottom: 0.5rem;
        }

        .notice-text {
            margin: 0 0 0.5rem;
            white-space: pre-wrap;
        }

        .notice-date {
            color: var(--text-muted);
            font-size: 0.8rem;
        }

        /* Вкладки кабинета: цветные пилюли — видно, что это кнопки, без серой
           полосы под ними. Активная залита акцентом, остальные — мягкой
           подложкой. Классы свои: общий tab-btn используется модалкой
           инструкций, и правки ломали бы её вид. */
        .cabinet-tabs {
            display: flex;
            flex-wrap: wrap;
            gap: 0.5rem;
            margin: 0 0 1.75rem;
        }

        .cabinet-tab {
            /* На узком экране общее правило для кнопок растягивает их в
               столбик — держим вкладки строками с переносом */
            flex: 1 1 140px;
            width: auto;
            margin: 0;
            padding: 0.7rem 1rem;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            background: var(--accent-soft);
            border: 1px solid transparent;
            border-radius: 12px;
            color: var(--accent);
            font-size: 0.95rem;
            font-weight: 600;
            white-space: nowrap;
            cursor: pointer;
            transition: background 0.2s ease, color 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
        }

        .cabinet-tab:hover {
            background: var(--accent-tint);
            border-color: var(--accent);
            color: var(--accent);
            transform: none;
        }

        .cabinet-tab:focus-visible {
            outline: 2px solid var(--accent);
            outline-offset: 2px;
        }

        .cabinet-tab.active {
            background: var(--accent-gradient);
            border-color: transparent;
            color: var(--accent-contrast);
            box-shadow: var(--shadow-accent-sm);
        }

        /* У выбранной вкладки фон заливной — ховер его не перекрашивает */
        .cabinet-tab.active:hover {
            background: var(--accent-gradient);
            color: var(--accent-contrast);
        }

        /* Срок ближайшего окончания прямо в названии вкладки: видно, не
           открывая карточки услуг */
        .cabinet-tab-badge {
            display: inline-block;
            margin-left: 0.4rem;
            padding: 0.1rem 0.55rem;
            border-radius: 999px;
            background: var(--accent);
            color: var(--accent-contrast);
            font-size: 0.75rem;
            font-weight: 700;
        }

        .cabinet-tab-badge.expired {
            background: var(--danger-bg);
            color: var(--danger-contrast);
        }

        /* На залитой вкладке бейдж наоборот светлый, иначе сливался бы с фоном */
        .cabinet-tab.active .cabinet-tab-badge {
            background: var(--accent-contrast);
            color: var(--accent);
        }

        .cabinet-tab.active .cabinet-tab-badge.expired {
            background: var(--danger-soft);
            color: var(--danger-text);
        }

        .cabinet-panel {
            display: none;
        }

        .cabinet-panel.active {
            display: block;
        }

        /* Заголовок панели уже назван вкладкой — срезаем лишний отступ сверху */
        .cabinet-panel > h2 {
            margin-top: 0;
        }

        /* Сводка по инвайтам: счётчики вместо длинного списка использованных */
        .invites-summary {
            max-width: 420px;
            margin: 1rem 0 1.25rem;
            padding: 1rem 1.25rem;
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 16px;
            box-shadow: var(--shadow-card);
        }

        .invites-summary .pay-summary {
            margin-bottom: 0;
        }

        /* В карточке услуги кнопки идут в ряд, а на узком экране — в столбик */
        .wg-service-actions {
            display: flex;
            flex-wrap: wrap;
            gap: 0.5rem;
        }

        .wg-service-actions button {
            margin-top: 0.75rem;
        }
    `;

    /** Дописывает стили кабинета в `<head>` — один раз за загрузку страницы. */
    function injectCabinetStyles() {
        if (document.getElementById('cabinetStyles')) return;

        const style = document.createElement('style');
        style.id = 'cabinetStyles';
        style.textContent = CABINET_STYLES;
        document.head.appendChild(style);
    }

    // ========== Вкладки кабинета ==========

    const CABINET_TABS = ['guard', 'vless', 'pay', 'invites'];

    /**
     * Показывает один раздел кабинета и прячет остальные.
     *
     * Выбор запоминаем: пользователь возвращается в кабинет — и попадает
     * туда же, где остановился, а не на первую вкладку.
     */
    function showCabinetTab(tabName) {
        if (!CABINET_TABS.includes(tabName)) tabName = CABINET_TABS[0];

        document.querySelectorAll('.cabinet-tab').forEach(tab => {
            const active = tab.dataset.cabinetTab === tabName;
            tab.classList.toggle('active', active);
            tab.setAttribute('aria-selected', active ? 'true' : 'false');
        });

        document.querySelectorAll('.cabinet-panel').forEach(panel => {
            panel.classList.toggle('active', panel.dataset.cabinetPanel === tabName);
        });

        try {
            localStorage.setItem('cabinetTab', tabName);
        } catch {
            // Приватный режим: вкладка просто не запомнится
        }
    }

    /** Восстанавливает вкладку, открытую в прошлый раз. */
    function restoreCabinetTab() {
        let saved = null;
        try {
            saved = localStorage.getItem('cabinetTab');
        } catch {
            // Приватный режим — открываем первую вкладку
        }
        showCabinetTab(saved || CABINET_TABS[0]);
    }

    /**
     * Бейдж на вкладке услуги — сколько дней осталось до ближайшего окончания.
     *
     * Показываем минимум, а не сумму: услуг может быть несколько, и важно
     * то, что истечёт раньше всех. Нет услуг — бейджа нет.
     */
    function updateTabBadge(tabName, services) {
        const badge = document.querySelector(
            `.cabinet-tab[data-cabinet-tab="${tabName}"] .cabinet-tab-badge`
        );
        if (!badge) return;

        const days = services
            .map(service => Number(service.days_left))
            .filter(value => Number.isFinite(value));

        if (!days.length) {
            badge.textContent = '';
            badge.classList.remove('expired');
            badge.classList.add('hidden');
            return;
        }

        const left = Math.trunc(Math.min(...days));
        badge.textContent = left > 0 ? `${left} дн.` : 'истёк';
        badge.classList.toggle('expired', left <= 0);
        badge.classList.remove('hidden');
    }

    // ========== Привязка Telegram ==========

    let telegramBotUsername = 'your_bot';

    async function loadBotConfig() {
        try {
            const data = await apiCall('/config/bot');
            telegramBotUsername = data.bot_username || 'your_bot';
            updateTelegramBotLink();
        } catch (err) {
            // Конфиг бота не критичен: кабинет работает и без него
        }
    }

    function updateTelegramBotLink() {
        const link = document.getElementById('telegramBotLink');
        if (link) {
            link.href = `https://t.me/${telegramBotUsername}`;
            link.textContent = `Открыть бота @${telegramBotUsername}`;
        }
    }

    function showTelegramLink() {
        document.getElementById('telegramLinkModal').classList.add('active');
        document.getElementById('telegramCodeResult').classList.add('hidden');
    }

    async function generateTelegramCode() {
        setLoading('generateCodeBtn', true);
        document.getElementById('telegramError').textContent = '';

        try {
            const result = await apiCall('/telegram/connect', { method: 'POST' });
            document.getElementById('telegramCode').textContent = result.code;
            document.getElementById('telegramCodeResult').classList.remove('hidden');
            // Ссылка открывает бота с /start <код> — привязка произойдёт сама
            if (result.deep_link) {
                const link = document.getElementById('telegramBotLink');
                if (link) {
                    link.href = result.deep_link;
                    link.textContent = `Открыть бота @${result.bot_username} и привязать`;
                }
            }
        } catch (err) {
            document.getElementById('telegramError').textContent = err.message;
        } finally {
            setLoading('generateCodeBtn', false);
        }
    }

    // ========== Админка ==========

    /** Открывает админку: ключ для вкладки спрашивает у API (только для админа). */
    async function openAdminPanel() {
        setLoading('adminPanelBtn', true);

        try {
            const data = await apiCall('/admin/key');
            window.open(`/admin?key=${encodeURIComponent(data.key)}`, '_blank', 'noopener');
        } catch (err) {
            alert('Админка недоступна: ' + err.message);
        } finally {
            setLoading('adminPanelBtn', false);
        }
    }

    // ========== Уведомления ==========

    function formatNoticeDate(value) {
        if (!value) return '';
        const date = new Date(value);
        return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU');
    }

    /** Рисует непрочитанные объявления админа. */
    function renderNotifications(notices) {
        const container = document.getElementById('notificationsList');
        if (!container) return;
        container.innerHTML = '';

        notices.forEach(notice => {
            const card = document.createElement('div');
            card.className = 'notice-card';

            const head = document.createElement('div');
            head.className = 'notice-head';

            const title = document.createElement('strong');
            title.textContent = notice.title || 'Уведомление';

            const dismiss = document.createElement('button');
            dismiss.className = 'btn-small';
            dismiss.textContent = 'Понятно';
            dismiss.onclick = () => markNotificationRead(notice.id, dismiss);

            head.append(title, dismiss);

            const text = document.createElement('p');
            text.className = 'notice-text';
            text.textContent = notice.message;

            const date = document.createElement('div');
            date.className = 'notice-date';
            date.textContent = formatNoticeDate(notice.created_at);

            card.append(head, text, date);
            container.appendChild(card);
        });
    }

    async function loadNotifications() {
        const data = await apiCall('/notifications');
        renderNotifications(data.notifications || []);
    }

    async function markNotificationRead(notificationId, button) {
        if (button) button.disabled = true;
        try {
            await apiCall(`/notifications/${notificationId}/read`, { method: 'POST' });
            await loadNotifications();
        } catch (err) {
            if (button) button.disabled = false;
        }
    }

    // ========== NuxGuard ==========

    async function loadWireGuard() {
        try {
            const services = await apiCall('/wireguard');
            donationServices.wireguard = services;
            updateTabBadge('guard', services);
            renderDonationServices();
            const container = document.getElementById('wgServicesList');
            container.innerHTML = '';

            if (!services.length) {
                container.innerHTML = '<p>Нет услуг NuxGuard. Создайте первую.</p>';
                return;
            }

            for (const s of services) {
                const div = document.createElement('div');
                div.className = 'wg-service';

                div.innerHTML = `
                    <strong>${escapeHtml(s.name)}</strong><br>
                    Осталось дней: <span class="days">${s.days_left}</span>
                `;

                const downloadBtn = document.createElement('button');
                downloadBtn.className = 'small';
                downloadBtn.textContent = 'Скачать конфиг';
                downloadBtn.onclick = async () => {
                    try {
                        const response = await fetch(`/wireguard/${s.id}/config`, {
                            headers: { 'Authorization': `Bearer ${jwtToken}` }
                        });

                        if (response.ok) {
                            const blob = await response.blob();
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement('a');
                            a.href = url;
                            a.download = `nuxguard_${escapeHtml(s.name)}.conf`;
                            a.click();
                            URL.revokeObjectURL(url);
                        } else {
                            alert('Ошибка скачивания');
                        }
                    } catch (err) {
                        alert('Ошибка: ' + err.message);
                    }
                };

                const deleteBtn = document.createElement('button');
                deleteBtn.className = 'small';
                deleteBtn.textContent = 'Удалить';
                deleteBtn.onclick = async () => {
                    if (confirm('Удалить услугу?')) {
                        try {
                            await apiCall(`/wireguard/${s.id}`, { method: 'DELETE' });
                            loadWireGuard();
                        } catch (err) {
                            alert('Ошибка удаления: ' + err.message);
                        }
                    }
                };

                const payBtn = document.createElement('button');
                payBtn.className = 'small';
                payBtn.textContent = '💳 Оплатить';
                payBtn.onclick = () => openPaymentFor(s.id);

                const actions = document.createElement('div');
                actions.className = 'wg-service-actions';
                actions.append(payBtn, downloadBtn, deleteBtn);

                div.appendChild(actions);
                container.appendChild(div);
            }
        } catch (err) {
            document.getElementById('wgServicesList').innerHTML =
                `<span class="error">Ошибка загрузки: ${escapeHtml(err.message)}</span>`;
        }
    }

    async function createWireguard() {
        const name = document.getElementById('wgName').value.trim();

        setLoading('createWgBtn', true);

        try {
            // Название необязательно: пустое — сервер придумает забавное сам
            const data = await apiCall('/wireguard', {
                method: 'POST',
                body: JSON.stringify(name ? { name } : {})
            });

            document.getElementById('createResult').innerHTML =
                `<span style="color:green">Услуга «${escapeHtml(data.name)}» создана</span>`;
            loadWireGuard();
            document.getElementById('wgName').value = '';

            setTimeout(() => {
                document.getElementById('createResult').innerHTML = '';
            }, 3000);
        } catch (err) {
            document.getElementById('createResult').innerHTML =
                `<span class="error">Ошибка: ${escapeHtml(err.message)}</span>`;
        } finally {
            setLoading('createWgBtn', false);
        }
    }

    // ========== NuxVLESS ==========

    async function loadVless() {
        try {
            const services = await apiCall('/remnawave');
            donationServices.remnawave = services;
            updateTabBadge('vless', services);
            renderDonationServices();
            const container = document.getElementById('vlessServicesList');
            container.innerHTML = '';

            if (!services.length) {
                container.innerHTML = '<p>Нет подписок NuxVLESS. Создайте первую.</p>';
                return;
            }

            for (const s of services) {
                const div = document.createElement('div');
                div.className = 'wg-service';

                div.innerHTML = `
                    <strong>${escapeHtml(s.name)}</strong><br>
                    Осталось дней: <span class="days">${s.days_left}</span><br>
                    ${s.link ? `<a href="${escapeHtml(s.link)}" target="_blank">🔗 Ссылка на подписку</a>` : '<span class="hint">Ссылка недоступна</span>'}
                `;

                const deleteBtn = document.createElement('button');
                deleteBtn.className = 'small';
                deleteBtn.textContent = 'Удалить';
                deleteBtn.onclick = async () => {
                    if (confirm('Удалить подписку?')) {
                        try {
                            await apiCall(`/remnawave/${s.id}`, { method: 'DELETE' });
                            loadVless();
                        } catch (err) {
                            alert('Ошибка удаления: ' + err.message);
                        }
                    }
                };

                const payBtn = document.createElement('button');
                payBtn.className = 'small';
                payBtn.textContent = '💳 Оплатить';
                payBtn.onclick = () => openPaymentFor(s.id);

                const actions = document.createElement('div');
                actions.className = 'wg-service-actions';
                actions.append(payBtn, deleteBtn);

                div.appendChild(actions);
                container.appendChild(div);
            }
        } catch (err) {
            document.getElementById('vlessServicesList').innerHTML =
                `<span class="error">Ошибка загрузки: ${escapeHtml(err.message)}</span>`;
        }
    }

    async function createVless() {
        const name = document.getElementById('vlessName').value.trim();

        setLoading('createVlessBtn', true);

        try {
            // Название необязательно: пустое — сервер придумает забавное сам
            const data = await apiCall('/remnawave', {
                method: 'POST',
                body: JSON.stringify(name ? { name } : {})
            });

            document.getElementById('createVlessResult').innerHTML =
                `<span style="color:green">Подписка «${escapeHtml(data.name)}» создана</span>`;
            loadVless();
            document.getElementById('vlessName').value = '';

            setTimeout(() => {
                document.getElementById('createVlessResult').innerHTML = '';
            }, 3000);
        } catch (err) {
            document.getElementById('createVlessResult').innerHTML =
                `<span class="error">Ошибка: ${escapeHtml(err.message)}</span>`;
        } finally {
            setLoading('createVlessBtn', false);
        }
    }

    // ========== Инвайты ==========

    async function copyToClipboard(text) {
        try {
            await navigator.clipboard.writeText(text);
            alert('✅ Скопировано');
        } catch (err) {
            // Clipboard API может быть недоступен (http, старый браузер)
            alert('Не удалось скопировать автоматически. Ссылка:\n' + text);
        }
    }

    /**
     * Ссылка на регистрацию по инвайту: с сервера приходит готовая,
     * локальный fallback — для старых ответов без поля registration_url.
     */
    function inviteLink(inv) {
        return inv.registration_url ||
            `${window.location.origin}/?invite=${encodeURIComponent(inv.code)}`;
    }

    /**
     * Сводка вместо полного списка: сколько рабочих ссылок осталось и
     * сколько ещё можно создать. Использованные ссылки уже мертвы и рисуются
     * только в ответе API — в интерфейсе они только занимали место.
     */
    function renderInvitesSummary(summary) {
        const container = document.getElementById('invitesSummary');
        const rows = [
            `<div><dt>Неиспользованных</dt><dd>${summary.unused}</dd></div>`,
        ];
        if (summary.remaining === null || summary.remaining === undefined) {
            rows.push('<div><dt>Можно создать ещё</dt><dd>без ограничений</dd></div>');
        } else {
            rows.push(
                `<div><dt>Можно создать ещё</dt><dd>${summary.remaining} из ${summary.quota}</dd></div>`
            );
        }
        container.innerHTML = `<dl class="pay-summary">${rows.join('')}</dl>`;
    }

    async function loadInvites() {
        const container = document.getElementById('invitesList');

        try {
            const summary = await apiCall('/invites/summary');
            renderInvitesSummary(summary);

            container.innerHTML = '';
            if (summary.invites.length === 0) {
                container.innerHTML = '<p>Рабочих ссылок нет — создайте инвайт.</p>';
                return;
            }

            for (const inv of summary.invites) {
                const div = document.createElement('div');
                div.className = 'service';

                const link = inviteLink(inv);
                div.innerHTML = `
                    <strong>Ссылка для друга:</strong>
                    <a href="${escapeHtml(link)}" target="_blank" rel="noopener">${escapeHtml(link)}</a>
                `;

                const copyBtn = document.createElement('button');
                copyBtn.textContent = '📋 Скопировать ссылку';
                copyBtn.onclick = () => copyToClipboard(link);
                div.appendChild(document.createElement('br'));
                div.appendChild(copyBtn);

                container.appendChild(div);
            }
        } catch (err) {
            container.innerHTML =
                `<span class="error">Ошибка загрузки: ${escapeHtml(err.message)}</span>`;
        }
    }

    async function createInvite() {
        setLoading('createInviteBtn', true);

        try {
            const invite = await apiCall('/invites', { method: 'POST' });
            loadInvites();
            const link = invite ? inviteLink(invite) : '';
            alert(`✅ Инвайт создан!\n\nОтправьте другу ссылку — он зарегистрируется и привяжет Telegram:\n${link}`);
        } catch (err) {
            alert('Ошибка: ' + err.message);
        } finally {
            setLoading('createInviteBtn', false);
        }
    }

    // ========== Оплата донатом ==========

    // Услуги для выбора: их уже грузят загрузчики NuxGuard и NuxVLESS,
    // поэтому отдельные запросы не нужны.
    let donationServices = { wireguard: [], remnawave: [] };
    let donationPayments = [];
    let currentDonationIntent = null;
    // Услуга, выбранная кнопкой «Оплатить» в карточке: список мог ещё не
    // отрисоваться, тогда выбор применится в renderDonationServices.
    let pendingDonationServiceId = null;

    const DONATION_STATUS_LABELS = {
        success: '✅ Зачислен',
        pending: '⏳ Ожидает оплаты',
    };

    /** Сумма без лишних нулей: 100.0 -> «100», 99.5 -> «99.5». */
    function formatAmount(amount) {
        return Number(amount).toFixed(2).replace(/\.?0+$/, '');
    }

    /** Услуги обоих видов с подписью типа — для выбора, сводки и истории. */
    function taggedDonationServices() {
        return [
            ...donationServices.wireguard.map(s => ({ ...s, kind: 'NuxGuard' })),
            ...donationServices.remnawave.map(s => ({ ...s, kind: 'NuxVLESS' })),
        ];
    }

    /** Название услуги вместе с типом: «Рабочая (NuxGuard)». */
    function serviceLabel(service) {
        return service.kind ? `${service.name} (${service.kind})` : service.name;
    }

    /** Услуга по id — чтобы подписать ею сводку и историю платежей. */
    function findDonationService(serviceId) {
        if (serviceId === null || serviceId === undefined) return null;
        return taggedDonationServices()
            .find(service => String(service.id) === String(serviceId)) || null;
    }

    /** Перерисовывает выбор услуги: NuxGuard и NuxVLESS вместе. */
    function renderDonationServices() {
        const select = document.getElementById('donationServiceSelect');
        if (!select) return;

        const previous = select.value;
        const services = taggedDonationServices();

        if (!services.length) {
            select.innerHTML = '<option value="">Сначала создайте услугу</option>';
            return;
        }

        // Тип пишем рядом с названием: в общем списке Guard и VLESS идут вперемешку
        select.innerHTML = services.map(s => {
            const left = s.days_left > 0
                ? `осталось ${s.days_left} дн.`
                : 'срок истёк';
            return `<option value="${s.id}">` +
                `${escapeHtml(`${serviceLabel(s)} — ${left}`)}</option>`;
        }).join('');

        // Выбор не сбрасываем: пользователь мог уже настроить оплату
        if (services.some(s => String(s.id) === previous)) {
            select.value = previous;
        }

        // Кнопка «Оплатить» в карточке могла сработать раньше, чем пришли услуги
        if (pendingDonationServiceId) {
            if (services.some(s => String(s.id) === pendingDonationServiceId)) {
                select.value = pendingDonationServiceId;
            }
            pendingDonationServiceId = null;
        }

        // История могла отрисоваться раньше услуг — дополняем названия
        if (donationPayments.length) renderDonationHistory();
    }

    /**
     * Открывает вкладку оплаты с уже выбранной услугой.
     * Так кнопка «💳 Оплатить» в карточке ведёт сразу к тарифам.
     */
    function openPaymentFor(serviceId) {
        const value = String(serviceId);
        pendingDonationServiceId = value;

        const select = document.getElementById('donationServiceSelect');
        if (select && [...select.options].some(option => option.value === value)) {
            select.value = value;
            pendingDonationServiceId = null;
        }

        showCabinetTab('pay');

        // Карточка могла быть внизу страницы — возвращаем к началу вкладок
        const tabs = document.querySelector('.cabinet-tabs');
        if (tabs) tabs.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    async function loadDonationPlans() {
        const form = document.getElementById('donationForm');
        const disabled = document.getElementById('donationDisabled');
        if (!form || !disabled) return;

        try {
            const data = await apiCall('/donations/plans');
            const plans = data.plans || [];
            const enabled = Boolean(data.enabled) && plans.length > 0;

            form.classList.toggle('hidden', !enabled);
            disabled.classList.toggle('hidden', enabled);
            if (!enabled) return;

            document.getElementById('donationPlanSelect').innerHTML = plans.map(plan =>
                `<option value="${escapeHtml(plan.id)}">` +
                `${plan.days} дней — ${formatAmount(plan.amount)} ${escapeHtml(plan.currency)}` +
                '</option>'
            ).join('');
        } catch (err) {
            form.classList.add('hidden');
            disabled.textContent = `Не удалось загрузить тарифы: ${err.message}`;
            disabled.classList.remove('hidden');
        }
    }

    /** Дёргает проверку доната в API: общая для карточки и истории. */
    function verifyDonation(paymentId) {
        return apiCall(`/donations/intent/${paymentId}/check`, { method: 'POST' });
    }

    function renderDonationIntent(intent, service) {
        currentDonationIntent = intent;

        document.getElementById('donationIntent').classList.remove('hidden');
        document.getElementById('donationService').textContent =
            service ? serviceLabel(service) : '—';
        document.getElementById('donationCode').textContent = intent.code;
        document.getElementById('donationAmount').textContent =
            `${formatAmount(intent.amount)} ${intent.currency}`;
        document.getElementById('donationDays').textContent = `${intent.days} дн.`;
        document.getElementById('donationStatus').textContent = '';

        const payLink = document.getElementById('donationPayLink');
        if (intent.donation_url) {
            payLink.href = intent.donation_url;
            payLink.classList.remove('hidden');
        } else {
            payLink.classList.add('hidden');
        }

        // Та же страница статуса, что открывается из бота: опрашивает API сама
        document.getElementById('donationWatchLink').href =
            `/donations/pay/${encodeURIComponent(intent.code)}`;

        document.getElementById('donationIntent')
            .scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    async function startDonation() {
        const planId = document.getElementById('donationPlanSelect').value;
        const serviceId = Number(document.getElementById('donationServiceSelect').value);
        const error = document.getElementById('donationError');

        error.textContent = '';
        error.classList.add('hidden');

        if (!planId || !serviceId) {
            error.textContent = 'Выберите тариф и услугу';
            error.classList.remove('hidden');
            return;
        }

        setLoading('donationIntentBtn', true);

        try {
            const intent = await apiCall('/donations/intent', {
                method: 'POST',
                body: JSON.stringify({ service_id: serviceId, plan_id: planId }),
            });
            renderDonationIntent(intent, findDonationService(serviceId));
        } catch (err) {
            error.textContent = err.message;
            error.classList.remove('hidden');
        } finally {
            setLoading('donationIntentBtn', false);
        }
    }

    async function checkDonation() {
        if (!currentDonationIntent) return;

        const statusEl = document.getElementById('donationStatus');
        statusEl.textContent = '';
        setLoading('donationCheckBtn', true);

        try {
            const status = await verifyDonation(currentDonationIntent.id);

            if (status.status === 'success') {
                const expires = status.expiration_date
                    ? `, услуга действует до ${new Date(status.expiration_date).toLocaleDateString('ru-RU')}`
                    : '';
                statusEl.innerHTML =
                    `<span style="color:green">✅ Оплата получена: ` +
                    `+${status.days} дней${escapeHtml(expires)}</span>`;
                loadWireGuard().catch(() => {});
                loadVless().catch(() => {});
                loadDonationHistory().catch(() => {});
            } else {
                statusEl.innerHTML =
                    '<span class="hint">Донат пока не найден. ' +
                    'Проверьте код в сообщении к донату и попробуйте через минуту.</span>';
            }
        } catch (err) {
            statusEl.innerHTML = `<span class="error">${escapeHtml(err.message)}</span>`;
        } finally {
            setLoading('donationCheckBtn', false);
        }
    }

    /** История платежей из кеша — перерисовывается, когда догрузятся услуги. */
    function renderDonationHistory() {
        const container = document.getElementById('donationHistory');
        if (!container) return;

        container.innerHTML = '';

        if (!donationPayments.length) {
            container.innerHTML = '<p class="hint">Платежей пока нет.</p>';
            return;
        }

        for (const payment of donationPayments) {
            const div = document.createElement('div');
            div.className = 'service';

            const status = DONATION_STATUS_LABELS[payment.status] || payment.status;
            const days = payment.credited_days ?? payment.days;
            const created = new Date(payment.created_at).toLocaleString('ru-RU');
            const service = findDonationService(payment.service_id);

            div.innerHTML = `
                <strong>${formatAmount(payment.amount)} ${escapeHtml(payment.currency)}</strong>
                <span class="pay-tag">${escapeHtml(status)}</span><br>
                ${days} дней${service ? ` · ${escapeHtml(serviceLabel(service))}` : ''}<br>
                <span class="hint">${escapeHtml(created)}</span>
            `;

            // Неподтверждённый платёж можно проверить позже из истории
            if (payment.status !== 'success') {
                const checkBtn = document.createElement('button');
                checkBtn.className = 'small';
                checkBtn.textContent = '✅ Проверить оплату';
                checkBtn.onclick = () => checkPaymentFromHistory(payment.id, checkBtn);
                div.appendChild(checkBtn);
            }

            container.appendChild(div);
        }
    }

    async function loadDonationHistory() {
        const container = document.getElementById('donationHistory');
        if (!container) return;

        try {
            donationPayments = await apiCall('/donations/payments');
            renderDonationHistory();
        } catch (err) {
            container.innerHTML =
                `<span class="error">Ошибка загрузки: ${escapeHtml(err.message)}</span>`;
        }
    }

    async function checkPaymentFromHistory(paymentId, button) {
        button.dataset.loading = 'true';

        try {
            const status = await verifyDonation(paymentId);

            if (status.status === 'success') {
                alert(`✅ Оплата получена: +${status.days} дней`);
                loadWireGuard().catch(() => {});
                loadVless().catch(() => {});
            } else {
                alert('Донат пока не найден. Проверьте код в сообщении к донату и попробуйте через минуту.');
            }
            loadDonationHistory();
        } catch (err) {
            alert('Ошибка проверки: ' + err.message);
        } finally {
            delete button.dataset.loading;
        }
    }

    // ========== Инструкции ==========

    function openInstructions() {
        document.getElementById('instructionsModal').classList.add('active');
    }

    function showInstructionTab(tabName) {
        document.querySelectorAll('.instruction-tab').forEach(tab => {
            tab.classList.remove('active');
        });
        // Активную кнопку ищем по data-tab: список вкладок может меняться,
        // и жёсткие индексы легко рассинхронизировать с разметкой.
        document.querySelectorAll('.instructions-tabs .tab-btn').forEach(btn => {
            btn.classList.toggle('active', btn.dataset.tab === tabName);
        });

        const tab = document.getElementById(`instruction-${tabName}`);
        if (tab) tab.classList.add('active');
    }

    // ========== Обработчики ==========

    document.getElementById('logoutBtn').onclick = logout;

    // Вкладки ловим делегированием: клик может прийти по бейджу внутри
    // кнопки, а разметку кабинета страница пересоздаёт при каждом входе
    const cabinetTabsNav = document.querySelector('.cabinet-tabs');
    if (cabinetTabsNav) {
        cabinetTabsNav.addEventListener('click', (event) => {
            const tab = event.target.closest('.cabinet-tab');
            if (tab) showCabinetTab(tab.dataset.cabinetTab);
        });
    }

    document.getElementById('createWgBtn').onclick = createWireguard;
    document.getElementById('createVlessBtn').onclick = createVless;
    document.getElementById('refreshInvitesBtn').onclick = loadInvites;
    document.getElementById('createInviteBtn').onclick = createInvite;
    document.getElementById('generateCodeBtn').onclick = generateTelegramCode;
    document.getElementById('adminPanelBtn').onclick = openAdminPanel;
    document.getElementById('donationIntentBtn').onclick = startDonation;
    document.getElementById('donationCheckBtn').onclick = checkDonation;
    document.getElementById('donationCopyBtn').onclick = () => {
        const code = document.getElementById('donationCode').textContent;
        if (code) copyToClipboard(code);
    };

    // Обработчики, которые вызывает разметка кабинета через `onclick`
    window.closeModal = closeModal;
    window.openInstructions = openInstructions;
    window.showInstructionTab = showInstructionTab;
    window.showTelegramLink = showTelegramLink;

    document.getElementById('wgName').onkeypress = (e) => {
        if (e.key === 'Enter') createWireguard();
    };

    document.getElementById('vlessName').onkeypress = (e) => {
        if (e.key === 'Enter') createVless();
    };

    // Закрытие по клику вне окна. Разметка кабинета вставляется уже после
    // загрузки страницы, поэтому listener'ы из landing.js её не покрывают.
    document.querySelectorAll('.modal').forEach(modal => {
        modal.addEventListener('click', (e) => {
            if (e.target === modal) modal.classList.remove('active');
        });
    });

    // ESC для закрытия модалок
    document.onkeydown = (e) => {
        if (e.key === 'Escape') {
            document.querySelectorAll('.modal.active').forEach(modal => {
                modal.classList.remove('active');
            });
        }
    };

    // ========== Старт ==========

    injectCabinetStyles();
    restoreCabinetTab();
    loadBotConfig();
    loadNotifications().catch(() => {});
    loadWireGuard().catch(() => {});
    loadVless().catch(() => {});
    loadInvites().catch(() => {});
    loadDonationPlans().catch(() => {});
    loadDonationHistory().catch(() => {});
})();
