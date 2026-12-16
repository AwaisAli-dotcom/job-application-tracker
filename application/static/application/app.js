document.querySelectorAll('.form-field input, .form-field select, .form-field textarea').forEach(function (field) {
    field.addEventListener('input', clearFieldError);
    field.addEventListener('change', clearFieldError);
});

function clearFieldError(event) {
    var fieldWrapper = event.target.closest('.form-field');
    var errorList = fieldWrapper ? fieldWrapper.querySelector('.errorlist') : null;

    if (errorList) {
        var errorId = errorList.id;
        var describedBy = event.target.getAttribute('aria-describedby');

        if (errorId && describedBy) {
            var remaining = describedBy.split(/\s+/).filter(function (id) {
                return id !== errorId;
            });

            if (remaining.length) {
                event.target.setAttribute('aria-describedby', remaining.join(' '));
            } else {
                event.target.removeAttribute('aria-describedby');
            }
        }

        errorList.remove();
    }

    event.target.removeAttribute('aria-invalid');
}

(function initializeApplicationNavigation() {
    var toggle = document.querySelector('[data-nav-toggle]');
    var sidebar = document.querySelector('[data-app-sidebar]');
    var overlay = document.querySelector('[data-nav-overlay]');
    var closeButton = document.querySelector('[data-nav-close]');

    if (!toggle || !sidebar || !overlay || !closeButton) {
        return;
    }

    var mobileQuery = window.matchMedia('(max-width: 860px)');
    var backgroundState = new Map();

    function setNavigationOpen(open, returnFocus, immediate) {
        var shouldOpen = mobileQuery.matches && open;
        var wasOpen = sidebar.classList.contains('is-open');
        var activeElement = document.activeElement;
        sidebar.style.transition = immediate ? 'none' : '';

        sidebar.classList.toggle('is-open', shouldOpen);
        document.body.classList.toggle('navigation-open', shouldOpen);
        toggle.setAttribute('aria-expanded', String(shouldOpen));
        toggle.setAttribute('aria-label', shouldOpen ? 'Close navigation' : 'Open navigation');
        overlay.hidden = !shouldOpen;
        closeButton.hidden = !mobileQuery.matches;

        if (shouldOpen) {
            sidebar.inert = false;
            sidebar.setAttribute('role', 'dialog');
            sidebar.setAttribute('aria-modal', 'true');
            window.requestAnimationFrame(function () {
                // Focus after the hidden-to-visible style change has been painted.
                window.requestAnimationFrame(function () {
                    if (sidebar.classList.contains('is-open')) {
                        sidebar.querySelector('.sidebar-primary-action').focus();
                    }
                });
            });
            if (!wasOpen) {
                Array.from(document.body.children).forEach(function (element) {
                    if (element !== sidebar && element !== overlay && element.tagName !== 'SCRIPT') {
                        backgroundState.set(element, element.inert);
                        element.inert = true;
                    }
                });
            }
        } else {
            backgroundState.forEach(function (wasInert, element) { element.inert = wasInert; });
            backgroundState.clear();
            sidebar.removeAttribute('role');
            sidebar.removeAttribute('aria-modal');
            if (mobileQuery.matches && (returnFocus || sidebar.contains(activeElement))) {
                toggle.focus();
            } else if (!mobileQuery.matches && activeElement === closeButton) {
                sidebar.querySelector('.sidebar-primary-action').focus();
            }
            sidebar.inert = mobileQuery.matches;
        }
    }

    toggle.addEventListener('click', function (event) {
        setNavigationOpen(toggle.getAttribute('aria-expanded') !== 'true', true, event.detail === 0);
    });

    overlay.addEventListener('click', function () {
        setNavigationOpen(false, true);
    });
    closeButton.addEventListener('click', function (event) {
        setNavigationOpen(false, true, event.detail === 0);
    });

    sidebar.querySelectorAll('a').forEach(function (link) {
        link.addEventListener('click', function () {
            if (mobileQuery.matches) {
                setNavigationOpen(false, false);
            }
        });
    });

    document.addEventListener('keydown', function (event) {
        if (toggle.getAttribute('aria-expanded') !== 'true') {
            return;
        }
        if (event.key === 'Escape') {
            event.preventDefault();
            setNavigationOpen(false, true, true);
        } else if (event.key === 'Tab') {
            var controls = Array.from(sidebar.querySelectorAll('a[href], button:not([disabled])')).filter(function (element) {
                return !element.hidden && element.getClientRects().length;
            });
            var first = controls[0];
            var last = controls[controls.length - 1];
            if (event.shiftKey && (document.activeElement === first || !sidebar.contains(document.activeElement))) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && (document.activeElement === last || !sidebar.contains(document.activeElement))) {
                event.preventDefault();
                first.focus();
            }
        }
    });

    mobileQuery.addEventListener('change', function () {
        setNavigationOpen(false, false, true);
    });

    setNavigationOpen(false, false, true);
}());

document.querySelectorAll('.account-menu').forEach(function (menu) {
    document.addEventListener('click', function (event) {
        if (menu.open && !menu.contains(event.target)) {
            menu.removeAttribute('open');
        }
    });

    menu.addEventListener('keydown', function (event) {
        if (event.key === 'Escape') {
            menu.removeAttribute('open');
            menu.querySelector('summary').focus();
        }
    });
});

document.querySelectorAll('form[data-max-upload-bytes]').forEach(function (form) {
    var inputs = Array.from(form.querySelectorAll('input[type="file"]'));
    var feedback = form.querySelector('[data-upload-feedback]');
    var maximum = Number(form.dataset.maxUploadBytes);

    function validateUploadBudget() {
        var total = inputs.reduce(function (size, input) {
            return size + Array.from(input.files).reduce(function (sum, file) {
                return sum + file.size;
            }, 0);
        }, 0);
        var message = total > maximum ? form.dataset.uploadLimitMessage : '';
        feedback.textContent = message;
        feedback.hidden = !message;
        inputs.forEach(function (input) {
            input.setCustomValidity(input.files.length ? message : '');
        });
        return !message;
    }

    inputs.forEach(function (input) {
        input.addEventListener('change', function () {
            var oldError = form.querySelector('[data-upload-server-errors]');
            if (oldError) {
                oldError.remove();
            }
            validateUploadBudget();
        });
    });
    form.addEventListener('submit', function (event) {
        if (!validateUploadBudget()) {
            event.preventDefault();
            inputs.find(function (input) { return input.files.length; }).reportValidity();
        }
    });
    validateUploadBudget();
});

document.querySelectorAll('[data-upload-zone]').forEach(function (zone) {
    var input = zone.querySelector('input[type="file"]');
    var filename = zone.querySelector('[data-file-name]');

    if (!input || !filename) {
        return;
    }

    function showSelectedFile() {
        filename.textContent = input.files.length ? input.files[0].name : 'No file selected';
    }

    input.addEventListener('change', showSelectedFile);

    ['dragenter', 'dragover'].forEach(function (eventName) {
        zone.addEventListener(eventName, function (event) {
            event.preventDefault();
            zone.classList.add('is-dragover');
        });
    });

    ['dragleave', 'drop'].forEach(function (eventName) {
        zone.addEventListener(eventName, function (event) {
            event.preventDefault();
            zone.classList.remove('is-dragover');
        });
    });

    zone.addEventListener('drop', function (event) {
        if (!event.dataTransfer.files.length) {
            return;
        }

        var transfer = new DataTransfer();
        transfer.items.add(event.dataTransfer.files[0]);
        input.files = transfer.files;
        input.dispatchEvent(new Event('change', {bubbles: true}));
    });
});

(function initializeJobImport() {
    var importer = document.querySelector('[data-job-import]');
    if (!importer) {
        return;
    }

    var form = importer.closest('form');
    var urlInput = form.elements.job_url;
    var button = importer.querySelector('[data-import-button]');
    var message = importer.querySelector('[data-import-message]');
    var allowedFields = [
        'company', 'job_title', 'location', 'employment_type', 'work_mode',
        'salary_min', 'salary_max', 'currency', 'source'
    ];
    var editedFields = new Set();
    var pending = false;

    allowedFields.forEach(function (name) {
        ['input', 'change'].forEach(function (eventName) {
            form.elements[name].addEventListener(eventName, function (event) {
                if (event.isTrusted) {
                    editedFields.add(name);
                }
            });
        });
    });

    function showMessage(text, isError) {
        message.textContent = text;
        message.classList.toggle('is-error', Boolean(isError));
    }

    urlInput.addEventListener('input', function () {
        if (!pending) {
            button.textContent = 'Import details';
            showMessage('', false);
        }
    });

    button.addEventListener('click', async function () {
        if (pending) {
            return;
        }
        var requestedUrl = urlInput.value.trim();
        if (!requestedUrl) {
            showMessage('Paste the URL of a specific job posting first.', true);
            urlInput.focus();
            return;
        }
        pending = true;
        button.disabled = true;
        button.textContent = 'Importing...';
        importer.setAttribute('aria-busy', 'true');
        showMessage('Importing job details...', false);
        var controller = new AbortController();
        var timeout = window.setTimeout(function () { controller.abort(); }, 12000);
        var imported = false;

        try {
            var response = await fetch(importer.dataset.jobImport, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {'X-CSRFToken': form.elements.csrfmiddlewaretoken.value},
                body: new URLSearchParams({url: requestedUrl}),
                signal: controller.signal
            });
            var result = await response.json();
            if (urlInput.value.trim() !== requestedUrl) {
                showMessage('The Job URL changed. Import again for the new URL.', false);
                return;
            }
            if (!response.ok || !result.ok) {
                showMessage(result.message || 'Import failed. You can still enter the details manually.', true);
                return;
            }

            var count = 0;
            allowedFields.forEach(function (name) {
                var field = form.elements[name];
                var value = result.data[name];
                if (value == null || value === '' || editedFields.has(name) ||
                    field.value.trim()) {
                    return;
                }
                if (field.tagName === 'SELECT' && !Array.from(field.options).some(function (option) {
                    return option.value === String(value);
                })) {
                    return;
                }
                field.value = String(value);
                field.dispatchEvent(new Event('input', {bubbles: true}));
                field.dispatchEvent(new Event('change', {bubbles: true}));
                count += 1;
            });
            var summary = count ? 'Imported ' + count + ' field' + (count === 1 ? '' : 's') +
                '. Review them before saving.' : 'Your existing values were kept. Review them before saving.';
            showMessage(summary + (result.warnings.length ? ' ' + result.warnings.join(' ') : ''), false);
            imported = true;
        } catch (error) {
            showMessage("We couldn't access this job page. You can still complete the form manually.", true);
        } finally {
            window.clearTimeout(timeout);
            pending = false;
            button.disabled = false;
            button.textContent = imported ? 'Imported' : 'Import details';
            importer.removeAttribute('aria-busy');
        }
    });
}());
