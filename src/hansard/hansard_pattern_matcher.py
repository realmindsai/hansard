import re

class HansardPatternMatcher:
    def __init__(self):
        # Pattern explanation:
        # ^                     Start of string
        # (?:The\s+)?          Optional "The" prefix
        # (?:[A-Z][a-zA-Z']*-?)* First or full caps words with optional hyphen/apostrophe
        # [A-Z]+               Fully capitalized portion
        # (?:\s+               Start of optional parts (roles, time)
        #   \([^)]+\)         Matches bracketed content
        # )*                   Allow multiple bracketed sections
        # \s*:\s*             Colon with optional whitespace
        self.speaker_pattern = r"^((?:[A-Z][a-zA-Z'-]*.?\s+){1,4}[A-Z][A-Za-z'-]+)(?:\s*\([^)]+\))*(?:\s+-\s+|\s*:)"
        self.speaker_pattern2 = r"^([A-Z][a-z]+[A-Z]+\s+)(?:\s*\([^)]+\))+\s*:"

    
    def find_speaker(self, line):
        """
        Find speaker in a single line of text.
        
        Args:
            line (str): Single line of text to search for speaker pattern
            
        Returns:
            str: The matched speaker text if found, None otherwise
        """
        if not line:
            return None
        # print(line)
            
        match = re.match(self.speaker_pattern, line.strip())
        if match:
            # Return the matched text without trailing whitespace and colon
            return match.group(1).rstrip(': ')
        match = re.match(self.speaker_pattern2, line.strip())
        if match:
            # Return the matched text without trailing whitespace and colon
            return match.group(1).rstrip(': ')
        return None



def test_specific_cases():


    test_inputs = [
        "Mary-Anne THOMAS (Macedon) (09:39): First speaker",
        "The SPEAKER: First speaker. ",
        "Ms D'AMBROSIO (Mill Park): Second speaker.",
        "Dr READ: First speaker",
        "Tim McCURDY (Ovens Valley): Second speaker.",
        "Vicki WARD (Eltham - Minister for Prevention of Family Violence, Minister for Employment) (10:02): Congratulations",
        "Ros SPENCE (Kalkallo - Minister for Agriculture, Minister for Community Sport, Minister for Carers and Volunteers) (10:00): There",
        "Lily D'AMBROSIO (Mill Park - Minister for Climate Action, Minister for Energy and Resources, Minister for the State Electricity Commission) (09:57): I r",
        "Melissa HORNE (Williamstown - Minister for Casino, Gaming and Liquor Regulation, Minister for Local Government, Minister for Ports and Freight, Minister for Roads and Road Safety) (09:54): I w",
        "Anthony CARBINES (Ivanhoe - Minister for Police, Minister for Crime Prevention, Minister for Racing) (09:48): I am pleased to i",
        "Mary-Anne THOMAS (Macedon - Leader of the House, Minister for Health, Minister for Health Infrastructure, Minister for Ambulance Services) (09:39): I move:",
        "Tim McCURDY (Ovens Valley) (10:15): My question is...",
        "Tim McCURDY (Ovens Valley) (10:18): I move:",
        "Mary-Anne THOMAS (Macedon) (09:39): First speaker",
        "Tim Richardson : asdfsadf",
        "Jade Benham : asfd",
        "Tim PALLAS (Werribee - Treasurer, Minister for Industrial Relations, Minister for Economic Growth) (14:40): asdf",
        "Jacinta Allan : I did not hear the question. I am happy to hear it again",
        "Gabrielle DE VIETRI (Richmond) (14:25):",
        "James Newbury : 118, under which I take personal offence.",
        "The ACTING SPEAKER (Paul Hamer) : What is your point of order?",
        "PaulineRICHARDS (Cranbourne) (10:14): asdf",
        "Mr BATCHELOR (Minister for Transport) - I", "Dr Dean - You weren’t listening!", "Mr LUPTON - It would have been a place kick.", "The ACTING SPEAKER (Mr Seitz) - Order!", "An Honourable Member - Was it?", "Mr LONEY - They have the wrong station."
   ]

    
    matcher = HansardPatternMatcher()
    for test in test_inputs:
        speaker = matcher.find_speaker(test)
        if not speaker:
            print(f" {test}")

if __name__ == "__main__":
    test_specific_cases()