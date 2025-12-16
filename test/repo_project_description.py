import os
import shutil  # Added for deleting folders
from langchain_community.document_loaders import GitLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.prompts import PromptTemplate
from langchain_core.runnables import RunnablePassthrough
from langchain_core.output_parsers import StrOutputParser

# --- CONFIGURATION ---
# 1. API Key (Replaced with placeholder for security)
os.environ["GOOGLE_API_KEY"] = "AIzaSyC4WuA44yFuq65K-XYt5OE4vy28BM_FrTM"

# 2. Select the GitHub Repo and Branch
REPO_URL = "https://github.com/abhinavsingh0923/resume-screening"
BRANCH = "master"

# 1. Extract the repo name
# rstrip removes trailing slashes, split gets the last part, replace removes .git if present
repo_name = REPO_URL.rstrip("/").split("/")[-1].replace(".git", "")

# 2. Use an f-string to inject the variable
TEMP_DIR = f"./temp_repo_data/{repo_name}" 

# Verification
print(f"Extracted Name: {repo_name}")
print(f"Target Directory: {TEMP_DIR}")

# 3. Job Description
JOB_DESCRIPTION = """
DevOps Engineer
The Opportunity:
Are you passionate about tackling challenging problems and building robust, scalable backend systems?
Join us in brainstorming and developing innovative solutions from the ground up.

Job Description:                
As a DevOps Engineer, your expertise in cloud infrastructure, automation, security, and monitoring will ensure seamless deployments.

Qualifications:                                 
●  2+ years of experience in DevOps or infrastructure engineering
●  Proficiency in AWS EKS, Docker, Kubernetes
●  Strong understanding of GitOps & CI/CD pipelines
●  Experience with Grafana or similar monitoring tools
●  Scripting skills for automation (e.g., Python, Bash)
"""

def load_and_process_repo(repo_url, branch):
    """
    Clones the repo, filters for code files, and splits them into chunks.
    """
    # Clean up existing temp dir if it exists from a previous failed run
    if os.path.exists(TEMP_DIR):
        shutil.rmtree(TEMP_DIR)

    print(f"📥 Cloning and loading repository: {repo_url}...")
    
    try:
        loader = GitLoader(
            clone_url=repo_url,
            repo_path=TEMP_DIR,
            branch=branch,
            file_filter=lambda file_path: file_path.endswith((".py", ".js", ".ts", ".md", ".ipynb", ".dockerfile", "Dockerfile", ".yaml", ".yml", ".sh"))
        )
        docs = loader.load()
        print(f"✅ Loaded {len(docs)} files.")
    except Exception as e:
        print(f"⚠️ Error loading repo: {e}")
        return []

    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=1500,
        chunk_overlap=200,
        separators=["\nclass ", "\ndef ", "\n\n", "\n", " ", ""]
    )
    splits = text_splitter.split_documents(docs)
    print(f"✂️ Split into {len(splits)} chunks.")
    return splits

def create_vector_store(splits):
    """
    Embeds the code chunks using HuggingFace and stores them in FAISS.
    """
    print("🧠 Generating Embeddings with HuggingFace (this may take a moment)...")
    embeddings = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")
    vectorstore = FAISS.from_documents(documents=splits, embedding=embeddings)
    print("💾 Vector store created successfully.")
    return vectorstore

def generate_resume_points(vectorstore, job_description):
    """
    Queries the vector store for code relevant to the JD and generates resume bullets.
    """
    print("✍️ Generating Resume Description...")
    
    # Setup the Retriever
    retriever = vectorstore.as_retriever(search_type="similarity", search_kwargs={"k": 8})
    
    # Using a slightly higher temperature to allow for better phrasing adaption
    llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash", temperature=0.7)

    # --- UPDATED PROMPT FOR 1 + 2 STRUCTURE ---
    template = """
    You are an expert technical resume writer.
    
    I have a GitHub repository containing my code. 
    Your goal is to write exactly 3 bullet points based on the provided Job Description (JD) and my Code Context.
    
    STRICT STRUCTURE RULES:
    1. **Bullet 1 (The "Builder" Point):** Focus ONLY on the main functionality/architecture of the project found in the code. What does this code actually do? (Do not focus on the JD here).
    2. **Bullet 2 & 3 (The "Hired" Points):** Focus on the Job Description requirements. Look for evidence in the code (libraries, patterns, or tools) that matches the JD keywords (e.g., Automation, API, CI/CD, Optimization).
    
    Formatting Rules:
    - Start each bullet with a strong Action Verb.
    - Keep each bullet under 20 words.
    - Use the "Action + Tool + Result" format.
    - Add a "Technologies Used" line at the very bottom.

    Job Description:
    {job_description}

    Context (My Code Snippets):
    {context}

    Required Output Format:
    * [Project Core] Built [System] using [Main Tech] to [Core Function] with logic.
    * [JD Alignment] Implemented [JD Keyword] using [Code Feature] for [Outcome] with the addition thing that enhance the logic and etc .
    * [JD Alignment] Engineered [JD Keyword] via [Code Feature] ensuring [Outcome].
    
    Technologies Used: [List of Key Technologies]
    """
    
    prompt = PromptTemplate.from_template(template)

    rag_chain = (
        {"context": retriever, "job_description": RunnablePassthrough()}
        | prompt
        | llm
        | StrOutputParser()
    )

    response = rag_chain.invoke(job_description)
    return response

# --- MAIN EXECUTION ---
if __name__ == "__main__":
    try:
        # 1. Load Repo
        splits = load_and_process_repo(REPO_URL, BRANCH)
        
        if splits:
            # 2. Create Embeddings & Vector DB
            vector_store = create_vector_store(splits)
            
            # 3. Generate Content
            resume_content = generate_resume_points(vector_store, JOB_DESCRIPTION)
            
            print("\n" + "="*40)
            print("✨ SUGGESTED RESUME PROJECT DESCRIPTION ✨")
            print("="*40 + "\n")
            print(resume_content)
        else:
            print("❌ No documents found or repo failed to load.")

    except Exception as e:
        print(f"❌ An error occurred: {e}")
        
    finally:
        # --- CLEANUP STEP ---
        if os.path.exists(TEMP_DIR):
            print("\n🧹 Cleaning up: Removing cloned repository...")
            try:
                shutil.rmtree(TEMP_DIR)
                print("✅ Temporary files removed.")
            except PermissionError:
                print("⚠️ Could not remove folder. You may need to close open files or run as Admin.")