-- Tangent opens on trails nobody asked for, so sexual and pornographic topics are kept out of trails, suggestions
-- and search. Not meant to be blocked: identities, relationships, health, anatomy, law, crimes, mainstream films.
-- graph_hygiene.py uses this same function, so a new month's concepts are checked too.
CREATE FUNCTION is_adult(title TEXT, description TEXT, summary TEXT) RETURNS BOOLEAN
    LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
SELECT coalesce(CASE
    WHEN title IN ('Perverted-Justice', 'Comfort women', 'Age of consent', 'Asexuality', 'Human sexuality', 'Kama Sutra',
                   'Incest taboo', 'Poverty porn', 'Porn star martini', 'Dildo, Newfoundland and Labrador',
                   'German camp brothels in World War II', 'German military brothels in World War II', 'Erotic thriller',
                   'Playboy lifestyle', 'LGBTQ grooming conspiracy theory') THEN false
    -- Found by reading what people click next to the topics the rules below catch.
    WHEN title IN ('Handjob', 'Frot', 'Intercrural sex', 'Double penetration', 'Pederasty', 'Artificial vagina', 'Ecchi',
                   'Human sexual activity', 'Omorashi', 'Ben Wa balls', 'Sex robot', 'Rape fantasy', 'Pink film', 'Loli',
                   'Urethral sounding', 'Cruising for sex', 'Pedophile advocacy groups', 'Gay bathhouse', 'Shunga',
                   'Attraction to transgender people', 'Asian fetish', 'De figuris Veneris', 'Outline of human sexuality',
                   'Foreplay', 'Casual sex', 'Eroticism', 'COPINE scale', 'Cum shot', 'Anilingus', 'Tribadism',
                   'Ingestion of semen in humans', 'Sex industry', 'Sexual content in film', 'Cuckold', 'Cuckquean',
                   'Nude photography', 'Prostate massage', 'WGCZ Holding', 'Édouard-Henri Avril', 'Webcam model',
                   'Sexploitation film', 'The Dream of the Fisherman''s Wife', 'Child sexuality', 'Folsom Street Fair',
                   'Cottaging', 'Human furniture', 'Anal eroticism', 'XBIZ Awards', 'Hitachi Magic Wand', 'Johnny Sins',
                   'Spanking', 'E621 (website)', 'Dog sex', 'Wet T-shirt contest', 'Saika Kawakita', 'Manuel Ferrara',
                   'Venus Butterfly', 'Urophagia', 'Cybersex', 'Ageplay', 'Fetish model', 'Belly fetish',
                   'Escort agency', 'Boku no Pico', 'Jules Jordan', 'Figging', 'Sleep sex', 'Fuck tree', 'Mick Blue',
                   'Same-sex sexual practices', 'Spreadeagle (position)', 'Lingam massage', 'Sexuality in Japan',
                   'Grok sexual deepfake scandal', 'Bondage rigger', 'Suspension bondage', 'Ethical Capital Partners',
                   'Gerard Damiano', 'Holly Randall', 'Chuck Traynor', 'Sex life', 'One-night stand', 'Sexual fantasy',
                   'Mia Khalifa', 'Mia Khalifa (song)', 'Glamour photography', 'Boudoir photography',
                   'Lana Rhoades', 'NHentai', 'Fakku', 'MyFreeCams', 'Ping pong show', 'Shōjo Tsubaki', 'Sasha Grey', 'Evan Seinfeld',
                   'Erotica', 'Lesbian erotica', 'Monster erotica', 'Victorian erotica', 'Tentacle erotica', 'Child sexual abuse', '2014 celebrity nude photo leak',
                   'No Nut November', 'NoFap', 'Blue Movie', 'Pelvic thrust', 'Fabian Thylmann', 'Raymond Horsch', 'HuCow',
                   'Nudes-A-Poppin''', 'Locktober', 'The Sex Factor', 'Adult video in Japan', 'Shemale', 'Phone sex',
                   'Female-led relationship', 'Le Coucher de la Mariée', 'Tom of Finland', 'Emmanuelle in Space') THEN true
    -- Bands, albums, paintings and the like that only have such a word in their name.
    WHEN description ~* '\m(band|album|song|single|bassist|musician|music|painting|torrent|novel|comedy|feminist)\M'
         AND description !~* '\m(porn\w*|erotic|sex)\M' THEN false
    ELSE title ~* '\m(porn\w*|hentai|lolicon|shotacon|eroge|bdsm|pa?edophilia|ephebophilia|hebephilia|necrophilia|zoophilia|bestiality|incest|sexting|masturbation|orgasm|gooning|milf|rule 34|striptease|dominatrix|dildo|playboy|onlyfans|prostitution|avn|erotic|paraphili\w*|strip clubs?|(hair|fur|shoe) fetishism)\M'
      OR title ~* '\((sexual act|sex position|sex toy|bdsm|sexual practice|sexual activity|sexuality)\)'
      OR title ~* '\m(sex(ual)? (position|toy|doll|machine|tape|act|slang|partner|stimulation|arousal|roleplay|work|worker)s?|(foot|breast|armpit|fat|hand|sexual|pvc) fetishism)\M'
      OR description ~* '\m(porn\w*|hentai|bdsm|paraphili\w*|sadomasochis\w*|sexually explicit|sex toys?|sexual fetish\w*|masturbat\w*|softcore|erotica|strip clubs?|stag film|adult (film|video|entertainment|toy|manga|model|camming)|child sexual abuse|erotic(?! (thriller|drama|comedy|horror|romance|romantic|psychological|mystery|novel|love|poe\w*|elegy|literature|film)))\M'
      OR description ~* '\m(oral sex|anal sex|group sex|sex acts?|sex positions?|sexual (acts?|activit(y|ies)|practices?|positions?|play|pleasure|stimulation|arousal|penetration|intercourse|gratification|fixation|partner|fascination)|sexualized|orgasm\w*|sex workers?|prostitutes?|prostitution|brothels?|stripper|striptease)\M'
      OR description ~* '^(sexual (interest|behaviou?r)|sex with)\M'
      OR first ~* '\mis an? [^,.]*(pornographic|hentai|sex toy|sex act|sexual act|sexual practice|erotic (art|photograph\w*|print|woodcut|magazine))\M'
      OR first ~* '\m(pornographic (film )?act(or|ress)|hardcore pornographic|softcore|pornographer|form of masturbation|group masturbation|a sexual fetish|style of bondage)\M'
    END, false)
FROM (SELECT (regexp_match(summary, '^.{0,60}?[^.]*\.'))[1] AS first) s
$$;

UPDATE concepts SET excluded_reason = 'adult'
WHERE excluded_reason IS NULL AND is_adult(title, short_description, summary);

COMMENT ON COLUMN concepts.excluded_reason IS 'list | date | no_summary | adult; NULL = usable. Set by pipelines/offline/graph_hygiene.py';
