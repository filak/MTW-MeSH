// MTW custom javascript 1.8.0

$(document).ready(function() {

    let promptCopiedFrame;

    $('#dismiss-translation-prompt-copied').on('click', function() {
        window.cancelAnimationFrame(promptCopiedFrame);
        $('#translation-prompt-copied').prop('hidden', true);
    });

    $('#copy-translation-prompt').on('click', async function() {
        window.cancelAnimationFrame(promptCopiedFrame);
        $('#translation-prompt-copied').prop('hidden', true);
        $('#translation-prompt-copy-failed').prop('hidden', true);
        try {
            const prompt = JSON.parse($('#translation-prompt').text());
            // eslint-disable-next-line n/no-unsupported-features/node-builtins -- This uses the browser Clipboard API.
            await window.navigator.clipboard.writeText(prompt);
            // Paint the hidden notice before showing fresh copy feedback.
            promptCopiedFrame = window.requestAnimationFrame(function() {
                promptCopiedFrame = window.requestAnimationFrame(function() {
                    $('#translation-prompt-copied').prop('hidden', false);
                });
            });
        } catch (error) {
            $('#translation-prompt-copy-failed').prop('hidden', false);
        }
    });

    $('[data-toggle="tooltip"]').tooltip()

    //$('[data-toggle="popover"]').popover();

    $(".modal-dialog").draggable({
        handle: ".modal-header"
    });

    $('#descriptorTabs a.nav-link').on('click', function() {
        $('#flashedMessage').empty();
    });

    $('.clearFlashed').on('click', function() {
        $('#flashedMessage').empty();
    });

    $('#editScopeNote').on('hidden.bs.modal', function(e) {
        $(this).find('form')[0].reset();
    });

    $('#showHistoryModal').on('hidden.bs.modal', function(e) {
        $(this).find('form')[0].reset();
        $(this).find('#noteAudit').val('');
    });

    $('#editNote').on('hidden.bs.modal', function(e) {
        $(this).find('form')[0].reset();
    });

    $('#scopeNoteTrx').on('input', function() {
        $('#editScopeNote').find('#scopeNoteTrxChanged').val('true');
    });

    $('#sourceNote').on('input', function() {
        $('#editScopeNote').find('#sourceNoteChanged').val('true');
    });

    $('#scopeNoteEng').on('input', function() {
        $('#editScopeNote').find('#scopeNoteEngChanged').val('true');
    });

    $('#noteTrx').on('input', function() {
        $('#editNote').find('#noteTrxChanged').val('true');
    });

    $('#editConcept-NEW').on('hidden.bs.modal', function(e) {
        $(this).find('form')[0].reset();
    });

    $('.formInputChanged').on('input change', function() {
        const formchangedId = $(this).data('formchanged');
        $(formchangedId).val('true');
    });

    $('.notrxToggle').on('change', function() {
        const isChecked = $(this).is(':checked');
        const termInputId = $(this).data('terminput');

        if (isChecked === true) {
            $(termInputId).find('input.termInput').prop('required', false);
            $(termInputId).find('input.termInput').attr('placeholder', 'PrefTerm ...');
        } else {
            $(termInputId).find('input.termInput').prop('required', true);
            $(termInputId).find('input.termInput').attr('placeholder', 'PrefTerm required ...');
        }
    });

    $('.deleteConceptButton').on('click', function() {
        const action = $(this).data('form-action');
        const propose = $(this).data('form-propose');

        let target;
        if (action === 'delete' || action === 'purge') {
            target = $(this).attr('title');
            $($.find(target + '-action')).val(action);
        } else {
            target = $(this).data('form');
        }

        $($.find(target + '-propose')).val(propose);
        $($.find(target + '-form')).trigger('submit');
    });

    $('#deleteConcept').on('show.bs.modal', function(e) {
        const target = $(e.relatedTarget).data('form');
        const active = $(e.relatedTarget).data('active');

        if (active === false) {
            $(e.currentTarget).find('#target-form-purge').attr('title', target);
            $(e.currentTarget).find('#target-form-purge').show();
            $(e.currentTarget).find('#target-form').hide();
        } else {
            $(e.currentTarget).find('#target-form').attr('title', target);
            $(e.currentTarget).find('#target-form').show();
            $(e.currentTarget).find('#target-form-purge').hide();
        }

        const concept = $(e.relatedTarget).data('concept');
        $(e.currentTarget).find('#deleteConceptUi').text(concept);
    });

    $('#editNote').on('show.bs.modal', function(e) {
        const predicate = $(e.relatedTarget).data('predicate');
        const note = $(e.relatedTarget).data('note');
        const tnote = $(e.relatedTarget).data('tnote');
        const label = $(e.relatedTarget).data('label');

        $(e.currentTarget).find('#noteLabel').val(label);
        $(e.currentTarget).find('#noteOriginal').val(tnote);
        $(e.currentTarget).find('#notePredicate').val(predicate);
        $(e.currentTarget).find('#notePredicateLabel').text(predicate);
        $(e.currentTarget).find('#noteDef').text(note);
        $(e.currentTarget).find('#noteDefault').val(note);
        $(e.currentTarget).find('#noteTrx').val(tnote ?? '');
        $(e.currentTarget).find('#noteTrxChanged').val('false');
    });

    $('#editScopeNote').on('show.bs.modal', function(e) {
        const label = $(e.relatedTarget).data('label');
        const cpid = $(e.relatedTarget).data('cpid');
        const active = $(e.relatedTarget).data('active');
        const concept = $(e.relatedTarget).data('concept');
        const scn = $(e.relatedTarget).data('scn');
        const scne = $(e.relatedTarget).data('scne');
        const scnt = $(e.relatedTarget).data('scnt');
        const sourceNote = $(e.relatedTarget).data('source-note') ?? '';
        const enable_scn = $(e.relatedTarget).data('enable');

        $(e.currentTarget).find('#scopeNoteTitle').text(label ?? '');
        $(e.currentTarget).find('#scopeNoteIdentifier').text(cpid ?? '');
        $(e.currentTarget).find('#conceptScopeNote').val(concept);
        $(e.currentTarget).find('#conceptScopeNoteLabel').val(label);
        $(e.currentTarget).find('#scopeNoteTrx').val(scnt ?? '');
        $(e.currentTarget).find('#sourceNote').val(sourceNote);
        $(e.currentTarget).find('#sourceNoteOriginal').val(sourceNote);
        $(e.currentTarget).find('#sourceNoteChanged').val('false');
        $(e.currentTarget).find('#scopeNoteDefault').val('');
        $(e.currentTarget).find('#editScopeNote-force').prop('checked', false);

        $(e.currentTarget).find('#scopeNoteTrxChanged').val('false');
        $(e.currentTarget).find('#scopeNoteEngChanged').val('false');

        $(e.currentTarget).find('#scopeNoteTrxOriginal').val(scnt);
        $(e.currentTarget).find('#scopeNoteEngOriginal').val(scne);

        if (enable_scn) {
            $(e.currentTarget).find('#scopeNoteDef').empty();
            $(e.currentTarget).find('#scopeNoteEngGroup').show();
            $(e.currentTarget).find('#scopeNoteEng').val(scne ?? '');
        } else {
            $(e.currentTarget).find('#scopeNoteEng').val('');
            $(e.currentTarget).find('#scopeNoteEngGroup').hide();
            $(e.currentTarget).find('#scopeNoteDef').text(scn);
            $(e.currentTarget).find('#scopeNoteDefault').val(scn);
        }

        if (active === false) {
            $(e.currentTarget).find('#editScopeNoteSave').prop('disabled', true);
            $(e.currentTarget).find('#editScopeNoteProp').prop('disabled', true);
            $(e.currentTarget).find('#scopeNoteEng').prop('disabled', true);
            $(e.currentTarget).find('#scopeNoteTrx').prop('disabled', true);
            $(e.currentTarget).find('#sourceNote').prop('disabled', true);
        } else {
            $(e.currentTarget).find('#editScopeNoteSave').prop('disabled', false);
            $(e.currentTarget).find('#editScopeNoteProp').prop('disabled', false);
            $(e.currentTarget).find('#scopeNoteEng').prop('disabled', false);
            $(e.currentTarget).find('#scopeNoteTrx').prop('disabled', false);
            $(e.currentTarget).find('#sourceNote').prop('disabled', false);
        }

    });

    $('#showHistoryModal').on('show.bs.modal', function(e) {
        const label = $(e.relatedTarget).data('label');
        const event = $(e.relatedTarget).data('event');
        const dui = $(e.relatedTarget).data('dui');
        const cui = $(e.relatedTarget).data('cui');
        const backlink = $(e.relatedTarget).data('backlink');
        const tstate = $(e.relatedTarget).data('tstate');
        const tstate_rep = $(e.relatedTarget).data('rstate');
        const resolvedby = $(e.relatedTarget).data('resolvedby');
        const updated = $(e.relatedTarget).data('updated');
        const anote = $(e.relatedTarget).data('note');
        const apid = $(e.relatedTarget).data('apid');
        const params = $(e.relatedTarget).data('params');
        const terms_old = $(e.relatedTarget).data('terms-old');
        const terms_new = $(e.relatedTarget).data('terms-new');
        const scnt_new = $(e.relatedTarget).data('scnt-new') ?? '';
        const scnt_old = $(e.relatedTarget).data('scnt-old') ?? '';
        const scn_new = $(e.relatedTarget).data('scn-new') ?? '';
        const scn_old = $(e.relatedTarget).data('scn-old') ?? '';

        const resby = resolvedby === 'None' ? '' : (resolvedby ?? '');

        const descpage = $(e.currentTarget).find('#updateAuditForm').data('descpage');

        const badgeClasses = ['info', 'danger', 'success', 'secondary', 'dark', 'light', 'warning',
            'primary'
        ];
        const badgeClass = badgeClasses.includes(tstate_rep) ? tstate_rep : 'secondary';
        $(e.currentTarget).find('#historyDescriptorLink').attr('href', descpage + 'dui:' +
            encodeURIComponent(dui));
        $(e.currentTarget).find('#historyDescriptorLabel').text(label ?? '');
        $(e.currentTarget).find('#historyEvent').text(event ?? '');
        $(e.currentTarget).find('#historyResolvedBy').text(resby);
        $(e.currentTarget).find('#historyState').attr('class', 'badge badge-' + badgeClass).text(
            tstate ?? '');
        $(e.currentTarget).find('#historyUpdated').text(updated ?? '');
        $(e.currentTarget).find('#historyParams').text(params ?? '');
        $(e.currentTarget).find('#historyTermsOld').text(terms_old ?? '');
        $(e.currentTarget).find('#historyTermsNew').text(terms_new ?? '');
        $(e.currentTarget).find('#updateAuditApid').val(apid);
        $(e.currentTarget).find('#updateAuditEvent').val(event);
        $(e.currentTarget).find('#updateAuditCui').val(cui);
        $(e.currentTarget).find('#updateAuditDui').val(dui);
        $(e.currentTarget).find('#updateAuditBack').val(backlink);

        $(e.currentTarget).find('#historyScntNew').text(scnt_new);
        $(e.currentTarget).find('#historyScntOld').text(scnt_old);
        $(e.currentTarget).find('#historyScnNew').text(scn_new);
        $(e.currentTarget).find('#historyScnOld').text(scn_old);

        $(e.currentTarget).find('#noteAudit').val('');
        $(e.currentTarget).find('#noteAuditLabel').empty();
        if (tstate === 'pending') {
            $(e.currentTarget).find('#auditRejectButt').show();
            $(e.currentTarget).find('#auditApproveButt').show();

        } else {
            $(e.currentTarget).find('#auditRejectButt').hide();
            $(e.currentTarget).find('#auditApproveButt').hide();
            const comment = anote === 'None' ? '' : (anote ?? '');
            $(e.currentTarget).find('#noteAudit').val(comment);
            $(e.currentTarget).find('#noteAuditLabel').text(comment);
        }
    });

    const historyParams = new URLSearchParams(window.location.search);
    if (historyParams.get('tab') === 'history' && historyParams.has('apid')) {
        const auditEntry = $('#accordionHistory a[data-apid]').filter(function() {
            return $(this).attr('data-apid') === historyParams.get('apid');
        })[0];
        $(auditEntry).closest('.collapse').collapse('show');
    }

    $('#modify-user-modal').on('show.bs.modal', function(e) {
        const formid = $(e.currentTarget).data('formid');

        const userid = $(e.relatedTarget).data('userid');
        const firstname = $(e.relatedTarget).data('firstname');
        const lastname = $(e.relatedTarget).data('lastname');
        const username = $(e.relatedTarget).data('username');
        const ugroup = $(e.relatedTarget).data('ugroup');
        const email = $(e.relatedTarget).data('email');
        const phone = $(e.relatedTarget).data('phone');
        const updated = $(e.relatedTarget).data('updated');

        $(e.currentTarget).find('#ugroup-' + formid).val(ugroup).trigger('change');

        $(e.currentTarget).find('#updatedUserName').text(username);
        $(e.currentTarget).find('#userLastUpdate').text('Updated  ' + updated);

        $(e.currentTarget).find('#uname-' + formid).val(username);
        $(e.currentTarget).find('#userid-' + formid).val(userid);
        $(e.currentTarget).find('#firstname-' + formid).val(firstname);
        $(e.currentTarget).find('#lastname-' + formid).val(lastname);
        $(e.currentTarget).find('#email-' + formid).val(email);
        $(e.currentTarget).find('#phone-' + formid).val(phone);

        const curname = $(e.currentTarget).data('curuser');
        if (username === curname) {
            $(e.currentTarget).find('#deleteUserButton').prop('disabled', true);
        } else {
            $(e.currentTarget).find('#deleteUserButton').prop('disabled', false);
            $(e.currentTarget).find('#deleteUserButton').attr('title', username);
        }
    });

    $('#deleteUser').on('show.bs.modal', function(e) {
        const target = $(e.relatedTarget).data('form');
        const uname = $(e.relatedTarget).attr('title');

        $(e.currentTarget).find('#delUserName').text(uname);
        $(this).find('#confirmDeleteUserButton').attr('title', target);
    });

    $('#confirmDeleteUserButton').on('click', function() {
        const target = $(this).attr('title');
        $($.find(target + '-action')).val('delete');
        $($.find(target + '-form')).trigger('submit');
    });

});
