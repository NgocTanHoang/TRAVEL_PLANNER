window.vivuPanelFocus = (panel, entry, onClose, fallback) => {
    let opener;
    function close() {
        if (panel.hidden) return;
        panel.hidden = true;
        onClose?.();
        (opener?.isConnected ? opener : fallback)?.focus();
        opener = null;
    }
    panel.addEventListener('keydown', event => {
        if (event.key === 'Escape') {
            event.preventDefault();
            close();
        }
        if (event.key !== 'Tab') return;
        const controls = [...panel.querySelectorAll('a[href], button, input, select, textarea, [tabindex]')]
            .filter(node => node.tabIndex >= 0 && !node.disabled && node.getClientRects().length);
        const first = controls[0];
        const last = controls.at(-1);
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    });
    return {
        open(trigger = document.activeElement) {
            if (panel.hidden) opener = trigger;
            panel.hidden = false;
            entry.focus();
        },
        close,
    };
};
