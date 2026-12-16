(function () {
    var draggedCard = null;
    var announcement = document.querySelector('[data-kanban-announcement]');

    function showFeedback(card, message, error) {
        var feedback = card.querySelector('[data-kanban-feedback]');
        feedback.textContent = message;
        feedback.hidden = false;
        feedback.classList.toggle('is-error', error);
        announcement.textContent = card.querySelector('h3').textContent + ': ' + message;
    }

    function setPending(card, pending) {
        card.dataset.pending = String(pending);
        card.setAttribute('aria-busy', String(pending));
        var locked = pending || card.dataset.uncertain === 'true';
        card.draggable = !locked;
        card.querySelector('select').disabled = locked;
        card.querySelector('[data-kanban-retry]').disabled = pending;
    }

    function applySavedStatus(card, data) {
        var select = card.querySelector('select');
        var option = Array.from(select.options).find(function (item) { return item.value === data.status; });
        if (!data.ok || !option || typeof data.status_label !== 'string') {
            throw new Error('Invalid status response');
        }
        var column = document.querySelector('.kanban-column[data-status="' + option.value + '"]');
        column.querySelector('.kanban-card-list').appendChild(card);
        card.dataset.savedStatus = option.value;
        select.value = option.value;
        var badge = card.querySelector('.status-badge');
        badge.textContent = data.status_label;
        badge.className = 'status-badge status-' + option.value;
        document.querySelectorAll('.kanban-column').forEach(function (item) {
            var count = item.querySelectorAll('.kanban-card').length;
            item.querySelector('.kanban-column-header span').textContent = count;
            var empty = item.querySelector('.kanban-empty');
            if (count && empty) {
                empty.remove();
            } else if (!count && !empty) {
                empty = document.createElement('p');
                empty.className = 'kanban-empty';
                empty.textContent = 'No applications';
                item.querySelector('.kanban-card-list').appendChild(empty);
            }
        });
    }

    async function requestStatus(url, options) {
        var controller = new AbortController();
        var timeout = window.setTimeout(function () { controller.abort(); }, 10000);
        try {
            var response = await fetch(url, Object.assign({
                credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
                headers: {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}
            }, options));
            if (response.redirected) {
                throw new Error('Sign-in required');
            }
            var data = await response.json();
            return {response: response, data: data};
        } finally {
            window.clearTimeout(timeout);
        }
    }

    async function reconcileStatus(card, reason) {
        var retryWasFocused = document.activeElement === card.querySelector('[data-kanban-retry]');
        card.dataset.uncertain = 'true';
        setPending(card, true);
        try {
            var result = await requestStatus(card.dataset.statusUrl);
            if (!result.response.ok) {
                throw new Error('Status unavailable');
            }
            applySavedStatus(card, result.data);
            card.dataset.uncertain = 'false';
            card.querySelector('[data-kanban-retry]').hidden = true;
            showFeedback(card, reason + ' Saved status: ' + result.data.status_label + '.', true);
        } catch (error) {
            showFeedback(card, 'Saved status could not be confirmed. Check your connection, then check saved status.', true);
            card.querySelector('[data-kanban-retry]').hidden = false;
        } finally {
            setPending(card, false);
            if (retryWasFocused && document.activeElement === document.body) {
                (card.dataset.uncertain === 'true' ? card.querySelector('[data-kanban-retry]') : card.querySelector('select')).focus();
            }
        }
    }

    async function updateStatus(card, status) {
        var select = card.querySelector('select');
        var restoreFocus = document.activeElement === select;
        select.value = card.dataset.savedStatus;
        if (card.dataset.pending === 'true' || card.dataset.uncertain === 'true' || status === card.dataset.savedStatus) {
            return;
        }
        setPending(card, true);
        showFeedback(card, 'Updating status…', false);
        var reason = 'The status change could not be completed.';
        try {
            var formData = new FormData();
            formData.append('status', status);
            var result = await requestStatus(card.dataset.updateUrl, {
                method: 'POST',
                headers: {
                    'X-CSRFToken': card.querySelector('[name="csrfmiddlewaretoken"]').value,
                    'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'
                },
                body: formData
            });
            if (!result.response.ok) {
                if (typeof result.data.error === 'string') {
                    reason = result.data.error;
                }
                throw new Error('Update rejected');
            }
            applySavedStatus(card, result.data);
            showFeedback(card, 'Moved to ' + result.data.status_label + '.', false);
        } catch (error) {
            await reconcileStatus(card, reason);
        } finally {
            setPending(card, false);
            if (restoreFocus && document.activeElement === document.body) {
                (select.disabled ? card.querySelector('[data-kanban-retry]') : select).focus({preventScroll: true});
            }
        }
    }

    document.querySelectorAll('.kanban-card').forEach(function (card) {
        card.querySelector('form').addEventListener('submit', function (event) {
            event.preventDefault();
            updateStatus(card, card.querySelector('select').value);
        });
        card.querySelector('[data-kanban-retry]').addEventListener('click', function () {
            reconcileStatus(card, 'Status checked.');
        });
        card.addEventListener('dragstart', function (event) {
            if (card.dataset.pending === 'true' || card.dataset.uncertain === 'true') {
                event.preventDefault();
                return;
            }
            draggedCard = card;
            event.dataTransfer.setData('text/plain', card.dataset.updateUrl);
            card.classList.add('is-dragging');
        });
        card.addEventListener('dragend', function () {
            card.classList.remove('is-dragging');
            draggedCard = null;
        });
    });

    document.querySelectorAll('.kanban-column').forEach(function (column) {
        column.addEventListener('dragover', function (event) { event.preventDefault(); });
        column.addEventListener('drop', function (event) {
            event.preventDefault();
            if (draggedCard) {
                updateStatus(draggedCard, column.dataset.status);
            }
        });
    });
}());
