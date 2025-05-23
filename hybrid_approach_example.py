def _is_likely_speech(self, last_text, text):
    """
    Hybrid approach to determine if text is likely speech using rules first,
    falling back to LLM only for ambiguous cases.
    """
    # Record the original text for logging
    original_last_text = last_text
    original_text = text
    
    # Normalize text for rule processing
    last_text_norm = last_text.strip() if last_text else ""
    text_norm = text.strip()
    
    # RULE SET 1: Clear cases where text is NOT speech (return False)
    if any([
        # Common procedural phrases that are always headers
        text_norm in ["Motion agreed to.", "Leave refused.", "Debate adjourned.", 
                      "Question agreed to.", "Debate resumed.", "Bills", "Ayes", "Noes"],
        
        # Titles and headings patterns
        text_norm.startswith("The ") and len(text_norm.split()) <= 4,
        
        # All uppercase text is likely a header
        text_norm == text_norm.upper() and len(text_norm) > 3,
        
        # Very short text that doesn't connect grammatically (likely a heading)
        len(text_norm.split()) <= 2 and not text_norm.lower().startswith(("and", "or", "but", "so", "as", "if")),
        
        # Text that matches specific patterns (e.g., starts with year, starts with "Royal")
        text_norm.startswith(("Royal ", "Part ", "Chapter ", "Division ")),
        
        # Text has certain patterns of names (e.g., Hon. NAME)
        re.match(r"^(The )?Hon(\.|ourable) [A-Z]", text_norm)
    ]):
        # Store decision with rule-based flag
        self._store_decision(original_last_text, original_text, "NO (Rule)", False, True)
        return False
        
    # RULE SET 2: Clear cases where text IS speech (return True)
    if any([
        # Continuations that complete sentences
        last_text_norm.endswith(("and", "or", "the", "a", "an", "-", "–", ",")),
        
        # Interjections are always part of the debate
        text_norm in ["A member interjected.", "An honourable member interjected.", 
                      "Members interjected.", "Honourable members interjected."],
        
        # Quoted continuations
        last_text_norm.count('"') % 2 == 1 and '"' in text_norm,
        
        # Continuations of lists
        last_text_norm.endswith(("-", "–", ";", ":")) and not text_norm.startswith(("The", "Mr", "Mrs", "Dr", "Hon")),
        
        # Grammatical continuations
        last_text_norm.endswith(("of", "by", "with", "for", "from", "to", "in", "on", "at")) and len(text_norm.split()) > 1
    ]):
        # Store decision with rule-based flag
        self._store_decision(original_last_text, original_text, "YES (Rule)", True, True)
        return True
    
    # AMBIGUOUS CASE: Use LLM for complex decisions
    prompt = f"""You are an expert in English parliamentary proceedings, and English grammar in general.
         The following are 2 pieces of text, from parliamentary proceedings.  
        Your job is to determine if the potential sentence continuation
        is a logical continuation of the sentence of the text, or if it is in fact a section header.  
        It is likely a section header if the previous sentence finishes, 
        and there is no grammatical sense having the potential sentence continuation appended to it.
        <text>
        {original_last_text}
        </text>
         <potential_sentence_continuation>
        {original_text}
        </potential_sentence_continuation>
        Is the potential_sentence_continuation a continuation of the sentence in the previous text? Answer with YES or NO only: 
        {original_text}"""
        
    response = self.model.prompt(prompt)
    response_text = response.text().strip()
    is_speech = "YES" in response_text.upper()
    
    # Store the LLM decision
    self._store_decision(original_last_text, original_text, response_text, is_speech, False)
    
    if is_speech:
        print(f"--------------------------\n{response_text}:{original_last_text}\n{original_text}")
    
    return is_speech

def _store_decision(self, last_text, current_text, response, is_speech, rule_based):
    """Store the decision in the database with additional flag for rule-based decisions"""
    with sqlite3.connect(self.db_path) as conn:
        c = conn.cursor()
        c.execute('''INSERT INTO llm_decisions
                    (last_text, current_text, prompt, response, is_speech, rule_based)
                    VALUES (?, ?, ?, ?, ?, ?)''',
                    (last_text, current_text, "", response, is_speech, rule_based))
        conn.commit()
