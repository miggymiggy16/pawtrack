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

    function updatePhoneCountry() {
      var region = phoneCountry.value;
      phoneCode.textContent = '+' + (dialCodes[region] || 63);
      var example = (window.PAWTRACK_PHONE_EXAMPLES || {})[region];
      phoneInput.placeholder = example || 'Enter local number';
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
