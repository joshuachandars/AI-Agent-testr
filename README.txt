AI AGENT - fixes code, builds things and answers questions
==========================================================

START IT


1. Install Python 3.13 (python.org) and Ollama (ollama.com/download). Both are free.
2. Double-click start.bat in this folder. The first time, it installs a Python
   library and downloads the AI model (about 7 GB). Then your browser opens the
   chat page.

Keep the black window open while you use the agent; close it to stop.

(In VS Code: right-click start.bat > Reveal in File Explorer, then double-click.)


On Mac or Linux (not tested):
    pip install -r requirements.txt
    ollama pull mimo-v2.6:9b
    python3 server.py


NO API KEY, NO ACCOUNT, NO BILL

The AI model is a free, open source, and cool agent that runs on your own local computer, inside Ollama. There is no key needed.
and your messages and files are not sent to an AI company. After the first
setup, chatting works without internet.

The price is quality and speed: a model this size makes more mistakes than the
big online ones. A graphics card with about 10 GB of memory is recommended.

To change the model, edit BASE_MODEL at the top of agent.py and run start.bat
again. Pick one marked "tools" at https://ollama.com/search?c=tools. The agent
refuses models whose name ends in "cloud", because those don't run on your
computer. If it runs slowly or out of memory, lower CONTEXT.


USE IT


1. Click Settings and enter the folder you want to work in, for example
     C:\Users\YOU\Documents\my-website
   If you don't choose one, it uses the "workspace" folder here.
2. Ask for something:
     - Find out why my page is blank and fix it
     - Build a calculator with HTML, CSS and JavaScript
     - Explain what this Python file does, line by line
     - Explain the difference between Git and GitHub
3. Review each change. Red lines are removed and green lines are added.
   Click Allow or Don't allow.
4. To see what it's reading, running and thinking, open "Steps and
   thinking" under the word Working.

It can work with any programming language. To RUN code, that language has to be
installed: Python is, but JavaScript outside a web page needs Node.js.


SAFEGUARDS
----------

- It asks before every file change, deletion and command. "Allow all file edits
  in this chat" skips the question for ordinary edits only.
- Its file tools only work inside the project folder.
- Files that look private (.env, keys, credentials) need permission to be read.
- It keeps the old version of files it edits or deletes, in data\backups.
- It pauses after 40 steps.
- Only this computer can open the page, and other websites can't control it.

PLEASE KNOW
- A command you allow can do anything you can do on this PC, including outside
  the project folder. If you don't understand a command, click Don't allow and
  ask the agent to explain it.
- A command you allow can use the internet, even though the AI itself doesn't.
- data\activity.log records actions and commands. Don't share the data folder.
- Reading ordinary project files happens without asking.
- AI makes mistakes. Test important changes.


THE CODE
--------

  agent.py           Python: the AI loop, tools and safeguards (settings at top)
  server.py          Python: connects the agent to the web page
  web\app.js         JavaScript: how the page behaves
  web\style.css      CSS: how it looks (colours are at the top)
  web\index.html     HTML: the page itself
  test_agent.py      free tests:  python test_agent.py
  fake_api.py        a pretend AI model used by the tests

The code is open source under the MIT licence; see LICENSE. The anthropic Python
library is only used to talk to Ollama, which understands the same requests. The
AI model and Ollama have their own licences.
