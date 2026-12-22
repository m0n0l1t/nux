/**
 * Лендинг Nux: вход, регистрация и загрузка кабинета.
 *
 * Кабинет (разметка и скрипт) в статике не лежит — сервер отдаёт его только
 * авторизованному пользователю (`GET /app`, см. routers/cabinet.py). Поэтому
 * анонимный посетитель получает только эту страницу.
 *
 * Файл обёрнут в IIFE: `landing.js` и код кабинета выполняются в одной
 * глобальной области, и общие имена (например, `closeModal`) не должны
 * сталкиваться.
 */
(function () {
    'use strict';

    let jwtToken = localStorage.getItem('jwt') || '';

    // ========== Утилиты ==========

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

    /** Запрос к API; ошибка несёт статус ответа, чтобы вызывающий решил сам. */
    async function apiCall(path, options = {}) {
        const headers = { 'Content-Type': 'application/json' };
        if (jwtToken) headers['Authorization'] = `Bearer ${jwtToken}`;

        const response = await fetch(path, { ...options, headers });

        if (!response.ok) {
            const error = new Error(extractErrorMessage(await response.text()));
            error.status = response.status;
            throw error;
        }

        if (response.status === 204) return null;

        return response.json();
    }

    function clearSession() {
        jwtToken = '';
        localStorage.removeItem('jwt');
        localStorage.removeItem('username');
    }

    function setLoading(elementId, loading) {
        const el = document.getElementById(elementId);
        if (!el) return;
        if (loading) {
            el.dataset.loading = 'true';
        } else {
            delete el.dataset.loading;
        }
    }

    function showError(elementId, message) {
        const el = document.getElementById(elementId);
        if (!el) return;
        el.textContent = message;
        el.classList.remove('hidden');
    }

    function clearError(elementId) {
        const el = document.getElementById(elementId);
        if (!el) return;
        el.textContent = '';
        el.classList.add('hidden');
    }

    // ========== Модальные окна ==========

    function showLoginModal() {
        document.getElementById('loginModal').classList.add('active');
        document.getElementById('loginUsername').focus();
    }

    function showRegisterModal() {
        document.getElementById('registerModal').classList.add('active');
        // Заблокированный код из ссылки не трогаем — сразу переходим к логину
        const inviteInput = document.getElementById('regInviteCode');
        const target = inviteInput.readOnly
            ? document.getElementById('regUsername')
            : inviteInput;
        target.focus();
    }

    /**
     * Поле «Код приглашения» в форме регистрации.
     *
     * Код, пришедший из ссылки-приглашения, показываем, но редактировать не даём:
     * `locked=true` делает поле read-only. При обычной регистрации поле остаётся
     * редактируемым (`locked=false`).
     */
    function setInviteCode(code, locked) {
        const input = document.getElementById('regInviteCode');
        input.value = code;
        input.readOnly = locked;
        input.title = locked ? 'Код приглашения из ссылки — изменить нельзя' : '';
    }

    /**
     * Ссылка-приглашение вида /?invite=<код>: сразу открываем регистрацию
     * с уже заполненным и заблокированным кодом.
     */
    function applyInviteFromUrl() {
        const inviteCode = new URLSearchParams(window.location.search).get('invite');
        if (!inviteCode) return;
        // Уже вошли — форма регистрации не открывается. Говорим об этом прямо,
        // иначе переход по ссылке выглядит как «ничего не произошло».
        if (jwtToken) {
            alert(
                'Вы уже вошли в аккаунт, поэтому форма регистрации не открыта. ' +
                'Ссылка-приглашение предназначена для нового пользователя.'
            );
            return;
        }
        setInviteCode(inviteCode.trim(), true);
        showRegisterModal();
    }

    function closeModal(modalId) {
        document.getElementById(modalId).classList.remove('active');
    }

    function switchToRegister(e) {
        e.preventDefault();
        closeModal('loginModal');
        showRegisterModal();
    }

    function switchToLogin(e) {
        e.preventDefault();
        closeModal('registerModal');
        showLoginModal();
    }

    // ========== Кабинет ==========

    function showLanding() {
        const landing = document.getElementById('landingPage');
        if (landing) landing.classList.remove('hidden');
        const root = document.getElementById('cabinetRoot');
        if (root) root.innerHTML = '';
    }

    /**
     * Загружает кабинет и показывает его вместо лендинга.
     *
     * Разметка и скрипт приходят одним ответом: отдельный публичный URL со
     * скриптом кабинета выдал бы анонимному посетителю всё содержимое.
     */
    async function openCabinet(username) {
        const root = document.getElementById('cabinetRoot');
        if (!root) return;

        try {
            const bundle = await apiCall('/app');

            root.innerHTML = bundle.html;

            const nameEl = document.getElementById('userName');
            if (nameEl) nameEl.textContent = username || bundle.username || '';

            // «⚙️ Админка» видна только админу: его Telegram привязан к ADMIN_TG
            const adminBtn = document.getElementById('adminPanelBtn');
            if (adminBtn) adminBtn.classList.toggle('hidden', !bundle.is_admin);

            // `<script>` из innerHTML не выполняется — создаём элемент вручную
            const script = document.createElement('script');
            script.textContent = bundle.js;
            document.body.appendChild(script);

            const landing = document.getElementById('landingPage');
            if (landing) landing.classList.add('hidden');
        } catch (err) {
            // Токен не подошёл (протух/удалён) — начинаем с лендинга.
            // Сетевую ошибку не лечим выходом: сессию оставляем на перезагрузку.
            if (err.status === 401 || err.status === 403 || err.status === 404) {
                clearSession();
            }
            showLanding();
        }
    }

    // ========== Аутентификация ==========

    /**
     * Вход по логину и паролю: сохраняет токен.
     *
     * Используется и формой входа, и регистрацией — после неё пользователь
     * сразу попадает в кабинет, а не в окно входа с просьбой ввести пароль снова.
     */
    async function signIn(username, password) {
        const data = await apiCall('/auth/token', {
            method: 'POST',
            body: JSON.stringify({ username, password })
        });

        jwtToken = data.access_token;
        localStorage.setItem('jwt', jwtToken);
        localStorage.setItem('username', username);
    }

    async function login() {
        const username = document.getElementById('loginUsername').value.trim();
        const password = document.getElementById('loginPassword').value;

        if (!username || !password) {
            showError('loginError', 'Заполните все поля');
            return;
        }

        setLoading('loginBtn', true);
        clearError('loginError');

        try {
            await signIn(username, password);

            closeModal('loginModal');
            document.getElementById('loginUsername').value = '';
            document.getElementById('loginPassword').value = '';
            clearError('loginError');

            await openCabinet(username);
        } catch (err) {
            showError('loginError', err.message);
        } finally {
            setLoading('loginBtn', false);
        }
    }

    async function register() {
        const inviteCode = document.getElementById('regInviteCode').value.trim();
        const username = document.getElementById('regUsername').value.trim();
        const password = document.getElementById('regPassword').value;

        if (!inviteCode || !username || !password) {
            showError('registerError', 'Заполните обязательные поля');
            return;
        }

        // Границы как в схеме UserRegisterRequest: длину проверяем до запроса,
        // иначе 422 приходит списком и объяснить его пользователю тяжело.
        if (username.length < 3 || username.length > 100) {
            showError('registerError', 'Логин должен быть от 3 до 100 символов');
            return;
        }

        if (password.length < 6) {
            showError('registerError', 'Пароль должен быть не менее 6 символов');
            return;
        }

        setLoading('registerBtn', true);
        clearError('registerError');

        try {
            const result = await apiCall('/auth/register', {
                method: 'POST',
                body: JSON.stringify({
                    invite_code: inviteCode,
                    username,
                    password
                })
            });

            const linked = result && result.message === 'Credentials linked';
            closeModal('registerModal');

            // Код из ссылки-приглашения уже применён — убираем его из адреса
            if (window.location.search) {
                window.history.replaceState({}, '', window.location.pathname);
            }

            // Очистка формы: снимаем блокировку кода из пригласительной ссылки
            setInviteCode('', false);
            document.getElementById('regUsername').value = '';
            document.getElementById('regPassword').value = '';
            clearError('registerError');

            // Сразу входим теми же данными: повторный ввод пароля после
            // регистрации только раздражает.
            try {
                await signIn(username, password);
            } catch (err) {
                // Аккаунт уже создан — второй раз регистрироваться не нужно
                document.getElementById('loginUsername').value = username;
                showLoginModal();
                showError('loginError', 'Аккаунт создан, но войти автоматически не удалось. Войдите вручную.');
                return;
            }

            await openCabinet(username);

            alert(linked
                ? '✅ Логин и пароль привязаны к аккаунту — вы вошли.'
                : '✅ Регистрация успешна! Вы вошли в кабинет.\n\nПривяжите Telegram кнопкой «📱 Привязать Telegram».');
        } catch (err) {
            showError('registerError', err.message);
        } finally {
            setLoading('registerBtn', false);
        }
    }

    // ========== Обработчики ==========

    // Функции, которые вызывает разметка лендинга через `onclick`
    window.showLoginModal = showLoginModal;
    window.showRegisterModal = showRegisterModal;
    window.switchToRegister = switchToRegister;
    window.switchToLogin = switchToLogin;
    window.closeModal = closeModal;

    document.getElementById('loginBtn').onclick = login;
    document.getElementById('registerBtn').onclick = register;

    document.getElementById('loginPassword').onkeypress = (e) => {
        if (e.key === 'Enter') login();
    };

    document.getElementById('regPassword').onkeypress = (e) => {
        if (e.key === 'Enter') register();
    };

    // Закрытие по клику вне окна
    document.querySelectorAll('.modal').forEach(modal => {
        modal.addEventListener('click', (e) => {
            if (e.target === modal) {
                modal.classList.remove('active');
            }
        });
    });

    // ========== Старт ==========

    const savedToken = localStorage.getItem('jwt');
    const savedUsername = localStorage.getItem('username');

    if (savedToken && savedUsername) {
        jwtToken = savedToken;
        openCabinet(savedUsername);
    } else {
        showLanding();
    }

    // Приглашение по ссылке /?invite=<код> открывает форму регистрации
    applyInviteFromUrl();
})();
