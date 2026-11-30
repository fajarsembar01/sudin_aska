/* Open a new activity form using the editable values of an existing activity. */
(function () {
    'use strict';
    document.addEventListener('DOMContentLoaded', function () {
        const modal = document.getElementById('addActivityModal');
        const form = document.getElementById('addActivityForm');
        const sourceData = document.getElementById('activityDuplicateSources');
        if (!modal || !form || !sourceData) return;
        const sources = new Map(JSON.parse(sourceData.textContent).map(item => [String(item.id), item]));
        const title = document.getElementById('addActivityModalTitle');
        const originalTitle = title.textContent;
        const notice = document.getElementById('activityDuplicateNotice');
        const saveButton = form.querySelector('button[type="submit"]');
        const originalSaveLabel = saveButton.textContent;

        function setField(name, value, label) {
            const field = form.elements.namedItem(name);
            if (!field) return;
            if (field.tagName === 'SELECT') {
                const values = (Array.isArray(value) ? value : [value]).filter(v => v !== null && v !== '').map(String);
                values.forEach(function (optionValue) {
                    if (Array.from(field.options).some(option => option.value === optionValue)) return;
                    // Retain historical names/codes that no longer appear in the active master list.
                    const text = label || optionValue;
                    if (field.tomselect) field.tomselect.addOption({value: optionValue, text: text});
                    else field.add(new Option(text, optionValue));
                });
                if (field.tomselect) field.tomselect.setValue(field.multiple ? values : (values[0] || ''));
                else Array.from(field.options).forEach(option => { option.selected = values.includes(option.value); });
            } else {
                field.value = value ?? '';
            }
            field.dispatchEvent(new Event('change', {bubbles: true}));
        }

        function resetForm() {
            form.reset();
            form.querySelectorAll('select').forEach(function (field) {
                if (field.tomselect) field.tomselect.clear(true);
                Array.from(field.options).forEach(option => { option.selected = false; });
            });
            // Hidden camera inputs and extra photo slots can outlive native reset().
            form.querySelectorAll('[name="field_photo_data"], input[type="file"]').forEach(field => { field.value = ''; });
            form.querySelectorAll('.image-doc-preview').forEach(function (preview) {
                preview.removeAttribute('src');
                preview.classList.add('d-none');
            });
            const confirmation = form.elements.namedItem('duplicate_confirmation');
            confirmation.value = '';
            confirmation.required = false;
            confirmation.setCustomValidity('');
            document.getElementById('activityDuplicateWarning').classList.add('d-none');
            form.querySelectorAll('.is-invalid').forEach(field => field.classList.remove('is-invalid'));
            if (window.renderFieldPhotoPreview) window.renderFieldPhotoPreview(form, 0);
            const storySelect = form.elements.namedItem('story_post_ids');
            if (storySelect && window.updateLivePhotoPickerSummary) window.updateLivePhotoPickerSummary(storySelect);
        }

        modal.addEventListener('show.bs.modal', function (event) {
            const id = event.relatedTarget?.dataset.duplicateActivityId;
            const source = sources.get(String(id));
            // Preserve an ordinary unsaved add form, but clear a previous duplication.
            if (!source && !form.dataset.duplicatingActivityId) return;
            resetForm();
            delete form.dataset.duplicatingActivityId;
            title.textContent = originalTitle;
            saveButton.textContent = originalSaveLabel;
            notice.classList.add('d-none');
            if (source) {
                setField('expense_type_id', source.expense_type_id, source.expense_type_name);
                setField('activity_name', source.activity_name);
                setField('bku_number', source.bku_number);
                setField('account_code', source.account_code);
                setField('realized_amount', Number(source.realized_amount || 0).toLocaleString('id-ID', {maximumFractionDigits: 2}));
                setField('vendor_id', source.vendor_id, source.vendor_name);
                setField('item_name', source.item_name);
                form.dataset.duplicatingActivityId = String(source.id);
                title.textContent = 'Duplikat Kegiatan';
                saveButton.textContent = 'Simpan sebagai Kegiatan Baru';
                notice.classList.remove('d-none');
            }
            if (window.updateAuditRequirements) window.updateAuditRequirements(form);
        });
    });
})();
