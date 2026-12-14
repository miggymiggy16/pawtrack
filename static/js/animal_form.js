/* PawTrack: animal registration field validation (visible, as you type). */
(function () {
  'use strict';

  var RULES = [
    { id: 'breed',         strip: /[^A-Za-z .'\-]/g, hint: 'Breed: letters only (spaces, dot, hyphen, apostrophe allowed).' },
    { id: 'age',           strip: /[^0-9.]/g,          hint: 'Age: numbers only, maximum 2 digits (e.g. 2 or 12.5).' },
    { id: 'owner_name',    strip: /[^A-Za-z .'\-]/g, hint: 'Owner name: letters only.' },
    { id: 'owner_mobile',  strip: /[^0-9 +\-]/g,      hint: 'Owner mobile number: numbers only.' }
  ];

  var species = document.getElementById('species');
  var breed = document.getElementById('breed');
  if (species && breed) {
    function updateBreedSuggestions() {
      if (species.value === 'Dog') breed.setAttribute('list', 'dog-breeds');
      else breed.removeAttribute('list');
    }

    species.addEventListener('change', updateBreedSuggestions);
    breed.addEventListener('change', function () {
      if (breed.value === 'Other') {
        breed.value = '';
        breed.focus();
      }
    });
    updateBreedSuggestions();
  }

  var phoneCountry = document.getElementById('owner_mobile_region');
  var phoneCode = document.getElementById('owner_mobile_code');
  var phoneInput = document.getElementById('owner_mobile');
  if (phoneCountry && phoneCode && phoneInput) {
    var dialCodes = {};
    (window.PAWTRACK_PHONE_COUNTRIES || []).forEach(function (country) {
      dialCodes[country[0]] = country[1];
    });

    // Per-country digit limits and on-the-fly spacing. PH = 10 digits starting
    // with 9, shown as 991 681 7189; the user cannot type past the limit.
    // Countries not listed fall back to a generous default so nothing is blocked
    // client-side before the strict server check runs.
    var PHONE_LIMITS = {
      PH: { maxDigits: 10, pattern: /^9\d{9}$/, groups: [3, 3, 4],
            hint: 'Philippine mobile: exactly 10 digits starting with 9 (e.g. 991 681 7189).' },
      US: { maxDigits: 10, pattern: /^[2-9]\d{9}$/, groups: [3, 3, 4],
            hint: 'US mobile: exactly 10 digits (e.g. 415 555 2671).' },
      CA: { maxDigits: 10, pattern: /^[2-9]\d{9}$/, groups: [3, 3, 4],
            hint: 'Canadian mobile: exactly 10 digits (e.g. 416 555 2671).' },
      GB: { maxDigits: 11, pattern: /^7\d{10}$/, groups: [5, 6],
            hint: 'UK mobile: exactly 11 digits starting with 7 (e.g. 7700 900123).' },
      AU: { maxDigits: 10, pattern: /^4\d{9}$/, groups: [4, 3, 3],
            hint: 'Australian mobile: exactly 10 digits starting with 4 (e.g. 0400 123 456).' }
    };
    var DEFAULT_MAX = 15;

    function countryName(region) {
      try {
        return new Intl.DisplayNames(['en'], { type: 'region' }).of(region) || region;
      } catch (e) {
        return region;
      }
    }

    function countryFlag(region) {
      return region.toUpperCase().replace(/./g, function (letter) {
        return String.fromCodePoint(letter.charCodeAt(0) + 127397);
      });
    }

    function limitFor(region) {
      return PHONE_LIMITS[region] ||
        { maxDigits: DEFAULT_MAX, pattern: null, groups: null, hint: '' };
    }

    function digitsOnly(value) {
      return (value || '').replace(/\D/g, '');
    }

    function countDigitsBefore(str, pos) {
      var count = 0;
      for (var i = 0; i < pos && i < str.length; i++) {
        if (str[i] >= '0' && str[i] <= '9') count++;
      }
      return count;
    }

    function positionAfterNDigits(formatted, n) {
      var count = 0;
      for (var i = 0; i < formatted.length; i++) {
        if (formatted[i] >= '0' && formatted[i] <= '9') {
          count++;
          if (count === n) return i + 1;
        }
      }
      return formatted.length;
    }

    function formatDigits(digits, groups) {
      if (!groups || groups.length === 0) return digits;
      var parts = [], i = 0;
      for (var g = 0; g < groups.length; g++) {
        if (i >= digits.length) break;
        var take = Math.min(groups[g], digits.length - i);
        parts.push(digits.slice(i, i + take));
        i += take;
      }
      if (i < digits.length) parts.push(digits.slice(i));
      return parts.join(' ');
    }

    function enforceLimit() {
      var rule = limitFor(phoneInput.getAttribute('data-region') || phoneCountry.value || 'PH');
      var oldCaret = Math.max(0, phoneInput.selectionStart || 0);
      var oldValue = phoneInput.value;
      var raw = digitsOnly(oldValue);
      if (raw.length > rule.maxDigits) raw = raw.slice(0, rule.maxDigits);
      var formatted = formatDigits(raw, rule.groups);
      if (formatted !== oldValue) {
        var nDigits = countDigitsBefore(oldValue, oldCaret);
        var newCaret = positionAfterNDigits(formatted, Math.min(nDigits, raw.length));
        phoneInput.value = formatted;
        try {
          phoneInput.setSelectionRange(newCaret, newCaret);
        } catch (e) { /* older browsers */ }
      }
      if (raw.length && rule.pattern && !rule.pattern.test(raw)) {
        flash(phoneInput, rule.hint || 'Invalid number for this country.');
      } else {
        flash(phoneInput, '');
      }
      phoneInput.setCustomValidity('');
    }

    function updatePhoneCountry() {
      var region = phoneCountry.value;
      phoneCode.textContent = '+' + (dialCodes[region] || 63);
      var example = (window.PAWTRACK_PHONE_EXAMPLES || {})[region];
      phoneInput.placeholder = example || 'Enter local number';
      phoneInput.setAttribute('data-region', region);
      enforceLimit();
    }

    // Strict per-country check: the number must be valid for the chosen country.
    function checkPhoneStrict() {
      var region = phoneInput.getAttribute('data-region') || phoneCountry.value || 'PH';
      var number = digitsOnly(phoneInput.value);
      if (!number) {
        flash(phoneInput, '');
        phoneInput.setCustomValidity('');
        return;
      }
      fetch('/animals/phone-check?region=' + encodeURIComponent(region) +
            '&number=' + encodeURIComponent(number), { credentials: 'include' })
        .then(function (res) { return res.json(); })
        .then(function (data) {
          if (data.valid) {
            flash(phoneInput, '');
            phoneInput.setCustomValidity('');
          } else {
            flash(phoneInput, 'Not a valid ' + region + ' mobile number.');
            phoneInput.setCustomValidity('Invalid number for ' + region);
          }
        }).catch(function () {
          // Fail closed: the server re-validates strictly on submit.
        });
    }

    (window.PAWTRACK_PHONE_COUNTRIES || []).forEach(function (country) {
      var region = country[0];
      var option = null;
      Array.prototype.some.call(phoneCountry.options, function (candidate) {
        if (candidate.value === region) {
          option = candidate;
          return true;
        }
        return false;
      });
      if (!option) {
        option = document.createElement('option');
        phoneCountry.appendChild(option);
      }
      option.value = region;
      option.textContent = countryFlag(region) + ' ' + countryName(region) +
        ' (+' + country[1] + ')';
    });
    phoneCountry.value = phoneCountry.getAttribute('data-selected') || 'PH';
    phoneCountry.addEventListener('change', updatePhoneCountry);
    phoneInput.addEventListener('input', enforceLimit);
    phoneInput.addEventListener('blur', checkPhoneStrict);
    updatePhoneCountry();
  }

  function noteFor(input) {
    var note = input.parentNode.querySelector('.input-error');
    if (!note) {
      note = document.createElement('small');
      note.className = 'input-error';
      note.setAttribute('role', 'alert');
      note.style.color = '#c0392b';
      note.style.display = 'block';
      note.style.marginTop = '4px';
      input.parentNode.appendChild(note);
    }
    return note;
  }

  function flash(input, message) {
    var note = noteFor(input);
    note.textContent = message;
    if (input._errTimer) clearTimeout(input._errTimer);
    input._errTimer = setTimeout(function () { note.textContent = ''; }, 4000);
  }

  // Block invalid characters at the moment they are typed.
  RULES.forEach(function (rule) {
    var input = document.getElementById(rule.id);
    if (!input || input.tagName !== 'INPUT') return;

    input.addEventListener('input', function () {
      var before = input.value;
      var after = before.replace(rule.strip, '');

      // Age: at most 2 whole digits and 1 decimal digit (no 3-digit ages).
      if (rule.id === 'age') {
        var parts = after.split('.');
        var whole = parts.shift().slice(0, 2);
        after = parts.length ? whole + '.' + parts.join('').slice(0, 1) : whole;
      }

      if (after !== before) {
        var caret = Math.max(0, (input.selectionStart || 0) - (before.length - after.length));
        input.value = after;
        try { input.setSelectionRange(caret, caret); } catch (e) { /* older browsers */ }
        flash(input, rule.hint);
      }
    });
  });

  // Show a visible inline message when a constrained field blocks submit.
  var constrained = document.querySelectorAll(
    'input[pattern], input[required], input[type="email"]'
  );
  Array.prototype.forEach.call(constrained, function (input) {
    input.addEventListener('invalid', function () {
      var msg = input.title;
      if (!msg) {
        if (input.type === 'email') msg = 'Enter a valid email address (e.g. juan@email.com).';
        else if (input.required) msg = 'This field is required.';
        else msg = 'Invalid value.';
      }
      noteFor(input).textContent = msg;
    });
  });
})();
