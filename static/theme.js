/**
 * Тема оформления: светлая и тёмная.
 *
 * Скрипт подключён в `<head>` без `defer`, поэтому `data-theme` появляется на
 * `<html>` раньше первой отрисовки — страница не мигает светлым фоном.
 * Без сохранённого выбора тема идёт за системной (`prefers-color-scheme`),
 * переключатель пишет выбор в `localStorage`.
 *
 * Файл лежит в публичной статике: он общий для лендинга, кабинета и служебных
 * страниц, но никаких сведений о том, что скрыто за входом, в нём нет.
 */
(function () {
    'use strict';

    const STORAGE_KEY = 'nuxTheme';
    const root = document.documentElement;
    const media = window.matchMedia
        ? window.matchMedia('(prefers-color-scheme: dark)')
        : null;

    /** Тема системы — она же тема по умолчанию. */
    function systemTheme() {
        return media && media.matches ? 'dark' : 'light';
    }

    /** Выбор пользователя; `null` — он ещё не переключал тему. */
    function savedTheme() {
        try {
            const value = localStorage.getItem(STORAGE_KEY);
            return value === 'dark' || value === 'light' ? value : null;
        } catch (err) {
            // Storage запрещён (приватный режим) — считаем, что выбора нет
            return null;
        }
    }

    function currentTheme() {
        return savedTheme() || systemTheme();
    }

    /** Ставит тему на <html>: по `data-theme` её и подхватывает CSS. */
    function apply(theme) {
        root.dataset.theme = theme;
    }

    function setTheme(theme) {
        try {
            localStorage.setItem(STORAGE_KEY, theme);
        } catch (err) {
            // Запомнить не удалось — тема проработает до перезагрузки
        }
        apply(theme);
    }

    function toggleTheme() {
        setTheme(currentTheme() === 'dark' ? 'light' : 'dark');
    }

    // Тема для текущей загрузки страницы
    apply(currentTheme());

    // Система переключилась, а свой выбор пользователь так и не сделал
    if (media) {
        const onSystemChange = function () {
            if (!savedTheme()) apply(systemTheme());
        };
        if (media.addEventListener) {
            media.addEventListener('change', onSystemChange);
        } else if (media.addListener) {
            media.addListener(onSystemChange); // Safari до 14
        }
    }

    /*
        Кнопки-переключатели могут появиться позже: кабинет вставляется через
        `innerHTML` уже после загрузки. Поэтому ловим клик делегированием на
        документе и ищем ближайший элемент с `data-theme-toggle`. Иконку
        рисует CSS (`::after`), синхронизировать её из JS не нужно.
    */
    document.addEventListener('click', function (event) {
        const target = event.target;
        if (!(target instanceof Element)) return;
        if (!target.closest('[data-theme-toggle]')) return;
        toggleTheme();
    });

    // Ручное управление из консоли и из других скриптов
    window.nuxTheme = {
        apply: apply,
        set: setTheme,
        toggle: toggleTheme,
        current: currentTheme,
    };
})();
