// Copy-for-AI (hansard-7pk).
//
// A copy button carries a ?format=md URL; we fetch it and put the response on
// the clipboard. The endpoint is the single source of truth — the same URL can
// be curl'd or shared, so the clipboard and the API can never drift.
//
// Delegated from document, so buttons swapped in by htmx work without rebinding.
(function () {
  var RESET_MS = 2600;
  // Above this, confirm before writing to the clipboard.
  var LARGE_BYTES = 1024 * 1024;

  function human(bytes) {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return Math.round(bytes / 1024) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
  }

  // Passages are separated by a horizontal rule in the markdown.
  function countPassages(text) {
    var m = text.match(/\n---\n/g);
    return m ? m.length + 1 : 1;
  }

  function flash(label, message, original) {
    label.textContent = message;
    setTimeout(function () { label.textContent = original; }, RESET_MS);
  }

  document.addEventListener('click', function (event) {
    var button = event.target.closest('[data-copy-url]');
    if (!button) return;
    event.preventDefault();

    var label = button.querySelector('[data-copy-label]');
    var original = label.textContent;
    label.textContent = 'Copying…';

    fetch(button.dataset.copyUrl, { headers: { Accept: 'text/markdown' } })
      .then(function (response) {
        if (!response.ok) throw new Error('HTTP ' + response.status);
        return response.text();
      })
      .then(function (text) {
        // Copying every match in full can run to megabytes. Ask before writing
        // something that large to the clipboard rather than truncating it —
        // a cut passage would invite the receiving AI to fill the gap, which
        // is the failure this feature exists to prevent (hansard-7pk).
        var size = new Blob([text]).size;
        if (size > LARGE_BYTES) {
          var ok = window.confirm(
            'This is ' + human(size) + ' across ' + countPassages(text) +
            ' passages — larger than many AI tools accept in one paste.\n\n' +
            'Copy all of it?');
          if (!ok) {
            flash(label, 'Not copied', original);
            return;
          }
        }
        return navigator.clipboard.writeText(text).then(function () {
          var n = countPassages(text);
          flash(label, 'Copied · ' + n + (n === 1 ? ' passage · ' : ' passages · ')
                       + human(new Blob([text]).size), original);
        });
      })
      .catch(function () {
        // Leave the user a way through rather than a dead end: the URL is
        // fetchable directly, so offer it.
        flash(label, 'Copy failed — open the URL', original);
        window.open(button.dataset.copyUrl, '_blank', 'noopener');
      });
  });
})();
