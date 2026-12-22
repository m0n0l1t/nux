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

    // ========== Баланс ==========

    async function loadBalance() {
        try {
            const balanceData = await apiCall('/billing/balance');
            const balanceEl = document.getElementById('balanceDisplay');
            if (balanceEl) {
                balanceEl.textContent = `💰 ${balanceData.balance_stars.toFixed(1)} ⭐️`;
            }
        } catch (err) {
            // Баланс не критичен — остальной кабинет продолжает работать
        }
    }

    // ========== NuxGuard ==========

    async function loadWireGuard() {
        try {
            const services = await apiCall('/wireguard');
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
                    Осталось дней: <span class="days">${s.days_left}</span><br>
                    Адрес: <code>${escapeHtml(s.address)}</code><br>
                    Публичный ключ: <code>${escapeHtml(s.public_key)}</code>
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

                div.appendChild(downloadBtn);
                div.appendChild(deleteBtn);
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

                div.appendChild(deleteBtn);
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
            alert('✅ Ссылка скопирована');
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

    async function loadInvites() {
        try {
            const invites = await apiCall('/invites');
            const container = document.getElementById('invitesList');
            container.innerHTML = '';

            if (invites.length === 0) {
                container.innerHTML = '<p>Нет созданных инвайтов.</p>';
                return;
            }

            for (const inv of invites) {
                const div = document.createElement('div');
                div.className = 'service';

                const used = inv.used_by_user_id
                    ? `✅ Использован (user ${inv.used_by_user_id})`
                    : '🟢 Не использован';
                const link = inviteLink(inv);

                div.innerHTML = `
                    ${used}<br>
                    Создан: ${new Date(inv.created_at).toLocaleString()}<br>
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
            document.getElementById('invitesList').innerHTML =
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

    // ========== Инструкции ==========

    function openInstructions() {
        document.getElementById('instructionsModal').classList.add('active');
    }

    function showInstructionTab(tabName) {
        document.querySelectorAll('.instruction-tab').forEach(tab => {
            tab.classList.remove('active');
        });
        document.querySelectorAll('.instructions-tabs .tab-btn').forEach(btn => {
            btn.classList.remove('active');
        });

        const tab = document.getElementById(`instruction-${tabName}`);
        if (tab) tab.classList.add('active');

        const buttons = document.querySelectorAll('.instructions-tabs .tab-btn');
        const tabIndex = { guard: 0, payment: 1 }[tabName];
        if (buttons[tabIndex]) buttons[tabIndex].classList.add('active');
    }

    // ========== Обработчики ==========

    document.getElementById('logoutBtn').onclick = logout;
    document.getElementById('createWgBtn').onclick = createWireguard;
    document.getElementById('createVlessBtn').onclick = createVless;
    document.getElementById('refreshInvitesBtn').onclick = loadInvites;
    document.getElementById('createInviteBtn').onclick = createInvite;
    document.getElementById('generateCodeBtn').onclick = generateTelegramCode;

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

    loadBotConfig();
    loadBalance().catch(() => {});
    loadWireGuard().catch(() => {});
    loadVless().catch(() => {});
    loadInvites().catch(() => {});
})();
