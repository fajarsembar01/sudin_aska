const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function fixture() {
    const handlers = {};
    const classes = () => ({add() {}, remove() {}});
    const field = (name, multiple = false) => ({name, value: '', tagName: 'INPUT', multiple,
        dispatchEvent() {}, setCustomValidity(value) { this.validity = value; }});
    const fields = Object.fromEntries(['expense_type_id', 'activity_name', 'bku_number', 'account_code',
        'realized_amount', 'vendor_id', 'item_name', 'duplicate_confirmation', 'story_post_ids'].map(name => [name, field(name)]));
    ['expense_type_id', 'activity_name', 'account_code', 'vendor_id', 'story_post_ids'].forEach(name => {
        const input = fields[name];
        input.tagName = 'SELECT';
        input.multiple = ['account_code', 'vendor_id', 'story_post_ids'].includes(name);
        input.options = [];
        input.add = option => input.options.push(option);
        input.tomselect = {
            clear() { input.value = ''; },
            addOption(option) { input.options.push({...option}); },
            setValue(value) { input.value = value; }
        };
    });
    const upload = {value: 'queued.jpg'}, camera = {value: 'data:image/old'};
    const preview = {classList: classes(), removeAttribute(name) { this[name] = null; }, src: 'old.jpg'};
    const save = {textContent: 'Simpan Kegiatan'};
    const form = {dataset: {}, elements: {namedItem: name => fields[name]},
        reset() {Object.values(fields).forEach(input => {input.value = '';});},
        querySelector: () => save,
        querySelectorAll(selector) {
            if (selector === 'select') return Object.values(fields).filter(input => input.tagName === 'SELECT');
            if (selector.includes('input[type="file"]')) return [upload, camera];
            if (selector === '.image-doc-preview') return [preview];
            return [];
        }
    };
    const source = {id: 8, activity_name: 'Pengembangan Perpustakaan', expense_type_id: 2,
        expense_type_name: 'Barang', bku_number: '0048', account_code: ['5.1', '5.2'],
        realized_amount: '14080000', vendor_id: [3, 4], vendor_name: 'Vendor A, Vendor B', item_name: 'Buku IPA'};
    const ids = {addActivityModal: {addEventListener(name, callback) { handlers[name] = callback; }},
        addActivityForm: form, activityDuplicateSources: {textContent: JSON.stringify([source, {...source, id: 9, item_name: 'Buku IPS', vendor_id: [5]}])},
        addActivityModalTitle: {textContent: 'Tambah Kegiatan BOS'}, activityDuplicateNotice: {classList: classes()},
        activityDuplicateWarning: {classList: classes()}};
    const context = {document: {getElementById: id => ids[id], addEventListener: (_, callback) => callback()},
        Event: class {}, Option: class {}, window: {renderFieldPhotoPreview() {}, updateLivePhotoPickerSummary() {}, updateAuditRequirements() {}}};
    vm.runInNewContext(fs.readFileSync('dashboard/static/js/monev-duplicate-activity.js', 'utf8'), context);
    const open = id => handlers['show.bs.modal']({relatedTarget: {dataset: id ? {duplicateActivityId: String(id)} : {}}});
    return {open, fields, form, upload, camera, preview, save, ids};
}

test('duplicate pre-fills new form with multiple account codes and vendors', () => {
    const f = fixture(); f.open(8);
    assert.equal(f.fields.activity_name.value, 'Pengembangan Perpustakaan');
    assert.equal(f.fields.expense_type_id.value, '2');
    assert.equal(f.fields.bku_number.value, '0048');
    assert.deepEqual(Array.from(f.fields.account_code.value), ['5.1', '5.2']);
    assert.deepEqual(Array.from(f.fields.vendor_id.value), ['3', '4']);
    assert.equal(f.fields.realized_amount.value, '14.080.000');
    assert.equal(f.fields.item_name.value, 'Buku IPA');
    assert.equal(f.save.textContent, 'Simpan sebagai Kegiatan Baru');
    assert.equal(f.ids.addActivityModalTitle.textContent, 'Duplikat Kegiatan');
});

test('duplicate clears queued attachments and old duplicate confirmation', () => {
    const f = fixture(); f.fields.duplicate_confirmation.value = 'kegiatan berbeda'; f.open(8);
    assert.equal(f.upload.value, ''); assert.equal(f.camera.value, ''); assert.equal(f.preview.src, null);
    assert.equal(f.fields.duplicate_confirmation.value, '');
    assert.equal(f.fields.duplicate_confirmation.required, false);
    assert.equal(f.fields.duplicate_confirmation.validity, '');
});

test('duplicating another record replaces all previous selected values', () => {
    const f = fixture(); f.open(8); f.open(9);
    assert.deepEqual(Array.from(f.fields.vendor_id.value), ['5']);
    assert.equal(f.fields.item_name.value, 'Buku IPS');
    assert.equal(f.form.dataset.duplicatingActivityId, '9');
});

test('ordinary add after duplication restores empty form and regular labels', () => {
    const f = fixture(); f.open(8); f.open();
    assert.equal(f.fields.activity_name.value, '');
    assert.equal(f.fields.bku_number.value, '');
    assert.equal(f.fields.vendor_id.value, '');
    assert.equal(f.form.dataset.duplicatingActivityId, undefined);
    assert.equal(f.ids.addActivityModalTitle.textContent, 'Tambah Kegiatan BOS');
    assert.equal(f.save.textContent, 'Simpan Kegiatan');
});

test('opening ordinary add preserves its existing unsaved draft', () => {
    const f = fixture(); f.fields.item_name.value = 'Draft belum disimpan'; f.open();
    assert.equal(f.fields.item_name.value, 'Draft belum disimpan');
});
